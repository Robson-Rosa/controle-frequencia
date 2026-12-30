"""Importação de funcionários e de saldos de folga a partir de CSV.

Usada pelos comandos de terminal e pela tela "Importar dados". Sempre "tudo ou nada": se qualquer
linha tiver erro, nada é gravado. A simulação mostra o resultado sem gravar.
"""
import csv
import io
import re
from dataclasses import dataclass, field

from django.db import transaction

from .models import (
    Equipe,
    FechamentoMes,
    Funcionario,
    SaldoFolga,
    normalizar_espacos,
    normalizar_posto,
    normalizar_re,
)

TAMANHO_MAXIMO = 1_000_000          # 1 MB: sobra para milhares de linhas
COLUNAS_FUNCIONARIOS = ["re", "posto_graduacao", "nome", "equipe", "ordem"]
COLUNAS_SALDOS = ["re", "contador", "pendentes"]
PADRAO_RE = re.compile(r"^[0-9A-Z]{3,12}-[0-9A-Z]$")
APELIDOS_EQUIPE = {"AGREGADO": "AGREGADOS", "ESCOLAR": "RONDA ESCOLAR"}

MODELO_FUNCIONARIOS = (
    "re;posto_graduacao;nome;equipe;ordem\n"
    "000001-0;Sd PM;FULANO DE TESTE;A;1\n"
    "000002-0;Cb PM;CICLANA DE TESTE;ADMINISTRATIVO;2\n"
)
MODELO_SALDOS = "re;contador;pendentes\n000001-0;12;1\n000002-0;0;0\n"


class ImportacaoErro(Exception):
    """Problema que impede de ler o arquivo (formato, colunas, tamanho)."""


@dataclass
class LinhaImportada:
    numero: int
    dados: dict
    acao: str            # "novo", "atualiza", "sem mudança"


@dataclass
class ResultadoImportacao:
    linhas: list = field(default_factory=list)
    erros: list = field(default_factory=list)
    gravado: bool = False

    def contar(self, acao: str) -> int:
        return sum(1 for linha in self.linhas if linha.acao == acao)

    @property
    def criados(self):
        return self.contar("novo")

    @property
    def atualizados(self):
        return self.contar("atualiza")

    @property
    def sem_mudanca(self):
        return self.contar("sem mudança")


def chave(texto: str) -> str:
    return normalizar_espacos(texto).upper()


def decodificar(bruto: bytes) -> str:
    """Aceita UTF-8 (com ou sem BOM) e o 'CSV' do Excel em português (Windows-1252)."""
    if len(bruto) > TAMANHO_MAXIMO:
        raise ImportacaoErro("Arquivo grande demais (máximo de 1 MB).")
    if b"\x00" in bruto:
        raise ImportacaoErro("O arquivo não parece ser um CSV de texto (use 'Salvar como CSV').")
    try:
        return bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        return bruto.decode("cp1252", errors="replace")


def ler_linhas(texto: str, colunas: list[str]) -> list[dict]:
    """Lê o CSV (separador ';' ou ','), confere as colunas e devolve as linhas."""
    amostra = texto.split("\n", 1)[0]
    delimitador = ";" if amostra.count(";") >= amostra.count(",") else ","
    leitor = csv.DictReader(io.StringIO(texto, newline=""), delimiter=delimitador)
    cabecalho = [(c or "").strip().lower() for c in (leitor.fieldnames or [])]
    faltando = [c for c in colunas if c not in cabecalho]
    if faltando:
        raise ImportacaoErro(
            f"Colunas ausentes no CSV: {', '.join(faltando)}. Esperado: {';'.join(colunas)}")
    leitor.fieldnames = cabecalho
    return [{k: (v or "") for k, v in linha.items() if k} for linha in leitor]


# ---------------------------------------------------------------- funcionários
def importar_funcionarios(texto: str, gravar: bool) -> ResultadoImportacao:
    equipes = {}
    for equipe in Equipe.objects.all():
        equipes[chave(equipe.nome)] = equipe
        equipes[chave(equipe.sigla)] = equipe
    if not equipes:
        raise ImportacaoErro("Nenhuma equipe cadastrada. Rode antes: python manage.py loaddata equipes codigos")
    linhas = ler_linhas(texto, COLUNAS_FUNCIONARIOS)

    resultado, vistos = ResultadoImportacao(), set()
    existentes = {f.re: f for f in Funcionario.objects.select_related("equipe")}
    with transaction.atomic():
        for numero, linha in enumerate(linhas, start=2):
            re_ = normalizar_re(linha["re"])
            nome = normalizar_espacos(linha["nome"])
            posto = normalizar_posto(linha["posto_graduacao"])
            nome_equipe = chave(linha["equipe"])
            nome_equipe = APELIDOS_EQUIPE.get(nome_equipe, nome_equipe)

            if not PADRAO_RE.match(re_):
                resultado.erros.append(f"Linha {numero}: R.E inválido '{linha['re']}'")
                continue
            if re_ in vistos:
                resultado.erros.append(f"Linha {numero}: R.E repetido no arquivo '{re_}'")
                continue
            vistos.add(re_)
            if not nome or not posto:
                resultado.erros.append(f"Linha {numero}: nome ou posto vazio (R.E {re_})")
                continue
            equipe = equipes.get(nome_equipe)
            if equipe is None:
                resultado.erros.append(f"Linha {numero}: equipe desconhecida '{linha['equipe']}' (R.E {re_})")
                continue
            try:
                ordem = int(linha["ordem"])
            except (TypeError, ValueError):
                resultado.erros.append(f"Linha {numero}: ordem inválida '{linha['ordem']}' (R.E {re_})")
                continue

            atual = existentes.get(re_)
            if atual is None:
                acao = "novo"
            elif (atual.posto_graduacao, atual.nome.upper(), atual.equipe_id, atual.ordem, atual.ativo) == (
                    posto, nome.upper(), equipe.id, ordem, True):
                acao = "sem mudança"
            else:
                acao = "atualiza"
            if acao != "sem mudança":
                Funcionario.objects.update_or_create(
                    re=re_, defaults={"posto_graduacao": posto, "nome": nome, "equipe": equipe,
                                      "ordem": ordem, "ativo": True})
            resultado.linhas.append(LinhaImportada(
                numero, {"R.E": re_, "Posto/Graduação": posto, "Nome": nome.upper(),
                         "Equipe": equipe.sigla, "Ordem": ordem}, acao))
        if resultado.erros or not gravar:
            transaction.set_rollback(True)
    resultado.gravado = gravar and not resultado.erros
    return resultado


# ---------------------------------------------------------------- saldos
def importar_saldos(texto: str, ano: int, mes: int, gravar: bool) -> ResultadoImportacao:
    if not 1 <= mes <= 12:
        raise ImportacaoErro("Mês inválido (use 1 a 12).")
    if not 2000 <= ano <= 2100:
        raise ImportacaoErro("Ano inválido.")
    if FechamentoMes.objects.filter(ano=ano, mes=mes, status=FechamentoMes.Status.FECHADO).exists():
        raise ImportacaoErro(
            f"O mês {mes:02d}/{ano} está fechado: o saldo dele foi gravado pelo fechamento. "
            "Para corrigir, reabra o mês (com justificativa) e feche de novo.")
    linhas = ler_linhas(texto, COLUNAS_SALDOS)

    por_re = {f.re: f for f in Funcionario.objects.all()}
    atuais = {s.funcionario_id: s for s in SaldoFolga.objects.filter(ano=ano, mes=mes)}
    resultado, vistos = ResultadoImportacao(), set()
    with transaction.atomic():
        for numero, linha in enumerate(linhas, start=2):
            re_ = normalizar_re(linha["re"])
            func = por_re.get(re_)
            if func is None:
                resultado.erros.append(f"Linha {numero}: R.E não cadastrado '{linha['re']}'")
                continue
            if re_ in vistos:
                resultado.erros.append(f"Linha {numero}: R.E repetido '{re_}'")
                continue
            vistos.add(re_)
            try:
                contador, pendentes = int(linha["contador"]), int(linha["pendentes"])
            except (TypeError, ValueError):
                resultado.erros.append(f"Linha {numero}: contador e pendentes devem ser números (R.E {re_})")
                continue
            if not 0 <= contador <= 13:
                resultado.erros.append(f"Linha {numero}: contador deve estar entre 0 e 13 (R.E {re_})")
                continue
            if pendentes < 0:
                resultado.erros.append(f"Linha {numero}: pendentes não pode ser negativo (R.E {re_})")
                continue
            atual = atuais.get(func.id)
            if atual is None:
                acao = "novo"
            elif (atual.contador_final, atual.pendentes_finais) == (contador, pendentes):
                acao = "sem mudança"
            else:
                acao = "atualiza"
            if acao != "sem mudança":
                SaldoFolga.objects.update_or_create(
                    funcionario=func, ano=ano, mes=mes,
                    defaults={"contador_final": contador, "pendentes_finais": pendentes})
            valor_antigo = f"{atual.contador_final} / {atual.pendentes_finais}" if atual else "-"
            resultado.linhas.append(LinhaImportada(
                numero, {"R.E": re_, "Nome": func.nome, "Contador": contador, "Pendentes": pendentes,
                         "Valor atual (contador / pendentes)": valor_antigo}, acao))
        if resultado.erros or not gravar:
            transaction.set_rollback(True)
    resultado.gravado = gravar and not resultado.erros
    return resultado
