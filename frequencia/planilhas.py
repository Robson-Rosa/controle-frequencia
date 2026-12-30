"""
Geração das planilhas mensais (XLSX e CSV).

  - Controle de Frequência: layout do modelo atual (equipes em faixas, dias do
    mês, D.A / A.A / ALE / GAP / INS, local e data por extenso, assinaturas).
    Os índices são FÓRMULAS do Excel: se alguém corrigir um código na planilha
    impressa em arquivo, os índices se recalculam sozinhos.
  - Controle de Direito a Folga Mensal: só as equipes de regime de 12h, com a
    contagem dia a dia, o dia em que o direito surge, a partir de que dia a
    folga pode ser tirada e o saldo pendente. Os valores vêm do motor de
    regras (regras.py) e do saldo gravado no mês anterior.

Segurança: textos digitados pelos usuários (nomes, OPM, assinaturas) nunca são
gravados como fórmula (XLSX) nem iniciam com =, +, - ou @ (CSV), o que
impediria a "injeção de fórmulas" ao abrir o arquivo no Excel.
"""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.pagebreak import Break
from openpyxl.worksheet.properties import PageSetupProperties

from .models import CodigoLancamento, FechamentoMes, Funcionario, Lancamento
from .regras import TABELA_PADRAO, calcular_indices, dias_no_mes
from .servicos import Apuracao, apurar_mes, funcionarios_do_mes, mes_anterior, tabela_codigos
from .utils import MESES_ABREV, SIGLAS_DIA, linha_local_data

# Rótulos impressos (iguais aos do modelo atual)
ROTULO_ELABORADOR = "ELABORADOR"
ROTULO_CONFERENTE = "CONFERÊNCIA"
ROTULO_COMANDANTE = "COMANDANTE"

# ---------------------------------------------------------------------------
# Estilo
# ---------------------------------------------------------------------------
FONTE = "Arial"
PRETO = "000000"
COR_FIM_SEMANA = "D9D9D9"
COR_INDICE = "FFFF00"
COR_EQUIPE = "FFC000"
COR_TEXTO_EQUIPE = "C00000"
COR_DIREITO = "92D050"          # 14º serviço cumprido
COR_DISPONIVEL = "C6EFCE"       # primeiro dia com folga disponível
COR_AM_USADA = "FFC7CE"
COR_AM_SEM_DIREITO = "FF0000"
COR_NEUTRO = "DDEBF7"           # serviços 0 e 1 (não contam)
COR_CINZA_TEXTO = "7F7F7F"

FINO = Side(style="thin", color=PRETO)
BORDA = Border(left=FINO, right=FINO, top=FINO, bottom=FINO)
CENTRO = Alignment(horizontal="center", vertical="center", wrap_text=True)
ESQUERDA = Alignment(horizontal="left", vertical="center", indent=1)

LARGURA_RE = 11
LARGURA_NOME = 30
LARGURA_DIA = 3.7
LINHAS_CABECALHO = 7            # título + bloco OPM + cabeçalho dos dias (repetidas ao imprimir)

ALTURA_LINHA = 15
ALTURA_EQUIPE = 16
ALTURA_LEGENDA = 11.5


def fonte(tamanho=9, negrito=False, cor=PRETO, italico=False) -> Font:
    return Font(name=FONTE, size=tamanho, bold=negrito, color=cor, italic=italico)


def preenchimento(cor: str) -> PatternFill:
    return PatternFill("solid", fgColor=cor)


# ---------------------------------------------------------------------------
# Escrita segura e células mescladas
# ---------------------------------------------------------------------------
def _definir(celula, valor) -> None:
    """Grava o valor; texto iniciado por '=' fica como TEXTO, nunca como fórmula."""
    celula.value = valor
    if isinstance(valor, str) and valor.startswith("="):
        celula.data_type = "s"


def _mesclar(ws, r1, c1, r2, c2, valor=None, fonte_=None, fundo=None,
             alinhamento=CENTRO, borda=True):
    if (r1, c1) != (r2, c2):
        ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            celula = ws.cell(r, c)
            if borda:
                celula.border = BORDA
            if fundo:
                celula.fill = preenchimento(fundo)
    topo = ws.cell(r1, c1)
    if valor is not None:
        _definir(topo, valor)
    topo.font = fonte_ or fonte()
    topo.alignment = alinhamento
    return topo


def _celula(ws, linha, coluna, valor=None, fonte_=None, fundo=None,
            alinhamento=CENTRO, borda=True, formato=None, formula=False):
    """formula=True só para as fórmulas geradas pelo próprio sistema (nunca para texto digitado)."""
    celula = ws.cell(linha, coluna)
    if valor is not None:
        if formula:
            celula.value = valor
        else:
            _definir(celula, valor)
    celula.font = fonte_ or fonte()
    celula.alignment = alinhamento
    if borda:
        celula.border = BORDA
    if fundo:
        celula.fill = preenchimento(fundo)
    if formato:
        celula.number_format = formato
    return celula


# ---------------------------------------------------------------------------
# Dados
# ---------------------------------------------------------------------------
@dataclass
class LinhaFrequencia:
    funcionario: Funcionario
    codigos: list[str]            # um por dia do mês; "" = sem lançamento


@dataclass
class BlocoEquipe:
    sigla: str
    linhas: list


def _lancamentos_do_mes(funcionarios, ano, mes) -> dict[int, dict[int, str]]:
    n = dias_no_mes(ano, mes)
    por_funcionario: dict[int, dict[int, str]] = defaultdict(dict)
    for l in Lancamento.objects.filter(
        funcionario__in=funcionarios, data__range=(date(ano, mes, 1), date(ano, mes, n))
    ):
        por_funcionario[l.funcionario_id][l.data.day] = l.codigo_id
    return por_funcionario


def montar_frequencia(ano: int, mes: int) -> list[BlocoEquipe]:
    n = dias_no_mes(ano, mes)
    funcionarios = funcionarios_do_mes(ano, mes)
    lanc = _lancamentos_do_mes(funcionarios, ano, mes)
    blocos: dict[int, BlocoEquipe] = {}
    for f in funcionarios:
        bloco = blocos.setdefault(f.equipe_id, BlocoEquipe(f.equipe.sigla, []))
        dias = lanc.get(f.id, {})
        bloco.linhas.append(LinhaFrequencia(f, [dias.get(d, "") for d in range(1, n + 1)]))
    return list(blocos.values())


def _mapa_de_datas(ano, mes, codigos) -> dict[date, str]:
    return {date(ano, mes, d): c for d, c in enumerate(codigos, start=1) if c}


@dataclass
class LinhaFolga:
    apuracao: Apuracao
    codigos: list[str]
    saldo_provisorio: bool = False     # o mês anterior ainda não foi fechado


def _formatar(data: date | None, completo=False) -> str:
    if data is None:
        return ""
    return f"{data:%d/%m/%Y}" if completo else f"{data:%d/%m}"


def montar_folga(ano: int, mes: int) -> list[BlocoEquipe]:
    n = dias_no_mes(ano, mes)
    apuracoes = apurar_mes(ano, mes)
    lanc = _lancamentos_do_mes([a.funcionario for a in apuracoes], ano, mes)
    ano_ant, mes_ant = mes_anterior(ano, mes)
    provisorio = FechamentoMes.objects.filter(ano=ano_ant, mes=mes_ant).exclude(
        status=FechamentoMes.Status.FECHADO).exists()
    blocos: dict[int, BlocoEquipe] = {}
    for a in apuracoes:
        f = a.funcionario
        bloco = blocos.setdefault(f.equipe_id, BlocoEquipe(f.equipe.sigla, []))
        dias = lanc.get(f.id, {})
        bloco.linhas.append(LinhaFolga(a, [dias.get(d, "") for d in range(1, n + 1)], provisorio))
    return list(blocos.values())


def observacoes_folga(a: Apuracao, ano: int, mes: int, completo=False,
                      saldo_provisorio=False) -> list[str]:
    r = a.resultado
    obs = []
    if saldo_provisorio:
        obs.append("saldo do mês anterior provisório (mês anterior não fechado)")
    if a.saldo_inicial_ausente:
        obs.append("sem saldo do mês anterior (contagem iniciada em 0)")
    if r.am_sem_direito:
        obs.append("AM sem direito em " + ", ".join(_formatar(d, completo) for d in r.am_sem_direito))
    adiante = [d for d in r.direitos_a_partir_de if (d.year, d.month) != (ano, mes)]
    if adiante:
        obs.append("novo direito a partir de " + ", ".join(_formatar(d, completo) for d in adiante))
    return obs


# ---------------------------------------------------------------------------
# Estrutura comum das duas planilhas
# ---------------------------------------------------------------------------
def _nova_planilha(titulo_aba: str, titulo_documento: str):
    wb = Workbook()
    ws = wb.active
    ws.title = titulo_aba
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 90
    wb.properties.creator = "Sistema de Controle de Frequência"
    wb.properties.title = titulo_documento
    return wb, ws


def _cabecalho_documento(ws, titulo: str, fechamento: FechamentoMes, ultima_col: int,
                         fim_bloco: int | None = None) -> None:
    """Linhas 1 a 4: título e bloco OPM / CÓD OPM / MÊS-ANO (alinhado à direita).

    fim_bloco: última coluna do bloco OPM (por padrão, a última da planilha).
    """
    ws.row_dimensions[1].height = 26
    ws.row_dimensions[2].height = 12
    ws.row_dimensions[3].height = 16
    ws.row_dimensions[4].height = 5
    _mesclar(ws, 1, 1, 1, ultima_col, titulo, fonte(16, True), borda=False)

    inicio = max(3, (fim_bloco or ultima_col) - 25)
    c_opm, c_cod, c_mes = inicio, inicio + 12, inicio + 21
    cinza = "F2F2F2"
    _mesclar(ws, 2, c_opm, 2, c_opm + 11, "OPM", fonte(8, True), cinza)
    _mesclar(ws, 2, c_cod, 2, c_cod + 8, "CÓD OPM", fonte(8, True), cinza)
    _mesclar(ws, 2, c_mes, 2, c_mes + 4, "MÊS/ANO", fonte(8, True), cinza)

    _mesclar(ws, 3, c_opm, 3, c_opm + 11, fechamento.opm.strip(), fonte(8, True))
    codigo = "".join(fechamento.cod_opm.split())
    if len(codigo) <= 9:
        for k in range(9):
            _celula(ws, 3, c_cod + k, codigo[k] if k < len(codigo) else None, fonte(9, True))
    else:
        _mesclar(ws, 3, c_cod, 3, c_cod + 8, codigo, fonte(8, True))
    _mesclar(ws, 3, c_mes, 3, c_mes + 4,
             f"{MESES_ABREV[fechamento.mes - 1]}/{str(fechamento.ano)[2:]}", fonte(10, True))


def _cabecalho_dias(ws, ano: int, mes: int, n: int, primeiro_dia: int) -> None:
    """Linhas 5 a 7: 'DIAS DO MÊS', número do dia e sigla do dia da semana."""
    ws.row_dimensions[5].height = 14
    ws.row_dimensions[6].height = 14
    ws.row_dimensions[7].height = 11
    _mesclar(ws, 5, primeiro_dia, 5, primeiro_dia + n - 1, "D I A S   D O   M Ê S", fonte(9, True))
    for d in range(1, n + 1):
        coluna = primeiro_dia + d - 1
        fim_semana = date(ano, mes, d).weekday() >= 5
        fundo = COR_FIM_SEMANA if fim_semana else None
        _celula(ws, 6, coluna, d, fonte(9, True), fundo)
        _celula(ws, 7, coluna, SIGLAS_DIA[date(ano, mes, d).weekday()], fonte(6), fundo)


def _faixa_equipe(ws, linha: int, sigla: str, ultima_col: int) -> None:
    ws.row_dimensions[linha].height = ALTURA_EQUIPE
    for c in range(1, ultima_col + 1):
        _celula(ws, linha, c, fundo=COR_EQUIPE)
    _celula(ws, linha, 2, sigla, fonte(10, True, COR_TEXTO_EQUIPE), COR_EQUIPE, ESQUERDA)


def _dividir_colunas(larguras: list[float], partes: int = 3) -> list[tuple[int, int]]:
    """Divide as colunas em grupos consecutivos de largura parecida (1-indexado)."""
    total = sum(larguras)
    grupos, inicio, acumulado = [], 1, 0.0
    for c, w in enumerate(larguras, start=1):
        acumulado += w
        if len(grupos) < partes - 1 and acumulado >= total * (len(grupos) + 1) / partes:
            grupos.append((inicio, c))
            inicio = c + 1
    grupos.append((inicio, len(larguras)))
    return grupos


def _assinaturas(ws, linha: int, larguras: list[float], fechamento: FechamentoMes, tipos) -> int:
    """Três caixas de assinatura (elaborador, conferente, comandante). Devolve a próxima linha."""
    dados = [
        (ROTULO_ELABORADOR, fechamento.elaborador_nome, fechamento.elaborador_funcao),
        (ROTULO_CONFERENTE, fechamento.conferente_nome, fechamento.conferente_funcao),
        (ROTULO_COMANDANTE, fechamento.comandante_nome, fechamento.comandante_funcao),
    ]
    grupos = _dividir_colunas(larguras, 3)
    alturas = {0: 15, 1: 18, 2: 18, 3: 18, 4: 14, 5: 14}
    for k, h in alturas.items():
        ws.row_dimensions[linha + k].height = h
        tipos[linha + k] = "rodape"
    for (c1, c2), (rotulo, nome, funcao) in zip(grupos, dados):
        # pequeno recuo entre as caixas: a última coluna de cada grupo fica de fora, exceto no último
        c2_caixa = c2 if (c1, c2) == grupos[-1] else max(c1, c2 - 1)
        _mesclar(ws, linha, c1, linha, c2_caixa, rotulo, fonte(10, True), borda=False)
        _mesclar(ws, linha + 1, c1, linha + 3, c2_caixa)
        _mesclar(ws, linha + 4, c1, linha + 4, c2_caixa, nome.strip(), fonte(9, True))
        _mesclar(ws, linha + 5, c1, linha + 5, c2_caixa, funcao.strip(), fonte(9))
    return linha + 6


def _legenda(ws, linha: int, c_ini: int, c_fim: int, cabecalho: tuple, itens: list[dict],
             com_extra: bool, tipos, larg_simbolo: int = 2) -> int:
    """Quadro de legenda. itens: simbolo, texto, extra, fundo, cor. Devolve a próxima linha."""
    c_texto_ini = c_ini + larg_simbolo
    c_texto_fim = c_fim - 2 if com_extra else c_fim

    def escrever(r, simbolo, texto, extra, fundo, cor, negrito):
        ws.row_dimensions[r].height = ALTURA_LEGENDA
        tipos[r] = "rodape"
        _mesclar(ws, r, c_ini, r, c_ini + larg_simbolo - 1, simbolo, fonte(7, True, cor or PRETO), fundo)
        _mesclar(ws, r, c_texto_ini, r, c_texto_fim, texto, fonte(7, negrito), alinhamento=ESQUERDA)
        if com_extra:
            _mesclar(ws, r, c_fim - 1, r, c_fim, extra, fonte(7, negrito))

    escrever(linha, cabecalho[0], cabecalho[1], cabecalho[2] if com_extra else None, "F2F2F2", None, True)
    for k, item in enumerate(itens, start=1):
        escrever(linha + k, item["simbolo"], item["texto"], item.get("extra"),
                 item.get("fundo"), item.get("cor"), False)
    return linha + len(itens) + 1


def _linha_local_data(ws, linha: int, c_fim: int, fechamento: FechamentoMes, emissao: date, tipos) -> None:
    ws.row_dimensions[linha].height = 16
    tipos[linha] = "rodape"
    _mesclar(ws, linha, 1, linha, c_fim, linha_local_data(fechamento.local, emissao),
             fonte(10, True), alinhamento=Alignment(horizontal="left", vertical="center"), borda=False)


def _quebras_de_pagina(ws, tipos, primeira: int, ultima: int, larguras: list[float]) -> list[int]:
    """Estima as quebras de página para não separar faixa de equipe do 1º funcionário
    nem dividir o rodapé (data, legenda e assinaturas) entre duas páginas."""
    largura_pt = sum(int(w * 7 + 5) for w in larguras) * 0.75
    escala = min(1.0, (842 - 2 * 0.4 * 72) / largura_pt)
    altura_cabecalho = sum((ws.row_dimensions[r].height or 15) for r in range(1, LINHAS_CABECALHO + 1))
    util = (595 - (0.5 + 0.6) * 72) / escala * 0.92 - altura_cabecalho
    h = {r: (ws.row_dimensions[r].height or ALTURA_LINHA) for r in range(primeira, ultima + 1)}
    inicio_rodape = next((r for r in range(primeira, ultima + 1) if tipos.get(r) == "rodape"), ultima + 1)
    quebras, acumulado, r = [], 0.0, primeira
    while r < inicio_rodape:
        exigido = h[r] + (h[r + 1] if tipos.get(r) == "equipe" and r + 1 < inicio_rodape else 0)
        if acumulado > 0 and acumulado + exigido > util:
            quebras.append(r - 1)
            acumulado = 0.0
        acumulado += h[r]
        r += 1
    altura_rodape = sum(h[x] for x in range(inicio_rodape, ultima + 1))
    if inicio_rodape <= ultima and acumulado > 0 and acumulado + altura_rodape > util:
        quebras.append(inicio_rodape - 1)
    return quebras


def _configurar_impressao(ws, fechamento, ultima_col, ultima_linha, quebras) -> None:
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_margins = PageMargins(left=0.4, right=0.4, top=0.5, bottom=0.6, header=0.25, footer=0.3)
    ws.print_options.horizontalCentered = True
    ws.print_title_rows = f"1:{LINHAS_CABECALHO}"
    ws.print_area = f"A1:{L(ultima_col)}{ultima_linha}"
    ws.oddFooter.center.text = "Página &P de &N"
    ws.oddFooter.center.size = 8
    ws.oddFooter.left.text = f"Situação do mês: {fechamento.get_status_display()}"
    ws.oddFooter.left.size = 8
    for linha in quebras:
        ws.row_breaks.append(Break(id=linha))
    ws.freeze_panes = f"C{LINHAS_CABECALHO + 1}"


def _bytes(wb) -> bytes:
    saida = io.BytesIO()
    wb.save(saida)
    return saida.getvalue()


def _cores_dos_codigos() -> dict[str, tuple[str, str]]:
    return {c.codigo: (c.cor_fundo, c.cor_fonte) for c in CodigoLancamento.objects.all()}


# ---------------------------------------------------------------------------
# Planilha 1: Controle de Frequência
# ---------------------------------------------------------------------------
def gerar_frequencia_xlsx(fechamento: FechamentoMes, emissao: date | None = None) -> bytes:
    ano, mes = fechamento.ano, fechamento.mes
    emissao = emissao or timezone.localdate()
    n = dias_no_mes(ano, mes)
    blocos = montar_frequencia(ano, mes)
    cores = _cores_dos_codigos()
    cadastro = list(CodigoLancamento.objects.all())
    descricoes = {c.codigo: c.descricao for c in cadastro}
    tabela = tabela_codigos()

    wb, ws = _nova_planilha("Frequência", f"Controle de Frequência {mes:02d}/{ano}")
    col_dia1 = 3
    col_ultimo_dia = col_dia1 + n - 1
    col_da = col_ultimo_dia + 1
    ultima_col = col_da + 4
    larguras = [LARGURA_RE, LARGURA_NOME] + [LARGURA_DIA] * n + [5.6] * 5
    for c, w in enumerate(larguras, start=1):
        ws.column_dimensions[L(c)].width = w

    _cabecalho_documento(ws, "CONTROLE DE FREQUÊNCIA", fechamento, ultima_col)
    _cabecalho_dias(ws, ano, mes, n, col_dia1)
    _mesclar(ws, 5, 1, 7, 1, "R.E", fonte(10, True))
    _mesclar(ws, 5, 2, 7, 2, "POSTO/GRAD/NOME", fonte(10, True))
    for k, nome in enumerate(["D.A", "A.A", "ALE", "GAP", "INS"]):
        _mesclar(ws, 5, col_da + k, 7, col_da + k, nome, fonte(9, True), COR_INDICE)

    tipos: dict[int, str] = {}
    linha = LINHAS_CABECALHO + 1
    primeira_de_dados = linha
    for bloco in blocos:
        _faixa_equipe(ws, linha, bloco.sigla, ultima_col)
        tipos[linha] = "equipe"
        linha += 1
        for item in bloco.linhas:
            f = item.funcionario
            ws.row_dimensions[linha].height = ALTURA_LINHA
            tipos[linha] = "func"
            _celula(ws, linha, 1, f.re, fonte(9), formato="@")
            _celula(ws, linha, 2, f"{f.posto_graduacao} {f.nome}", fonte(9), alinhamento=ESQUERDA)
            for d, codigo in enumerate(item.codigos, start=1):
                fim_semana = date(ano, mes, d).weekday() >= 5
                fundo_cod, fonte_cod = cores.get(codigo, ("", ""))
                fundo = fundo_cod or (COR_FIM_SEMANA if fim_semana else None)
                cor = fonte_cod or PRETO
                if codigo == "AUS":                 # célula preta sólida, como no modelo atual
                    cor = fundo_cod or PRETO
                numerico = codigo in tabela and tabela[codigo].valor is not None
                valor = int(codigo) if numerico and codigo.isdigit() else (codigo or None)
                _celula(ws, linha, col_dia1 + d - 1, valor, fonte(8, False, cor), fundo)
            # Valores calculados pelo mesmo motor da tela (não são fórmulas: aparecem em qualquer
            # visualizador, inclusive os que não recalculam planilhas).
            ind = calcular_indices(ano, mes, _mapa_de_datas(ano, mes, item.codigos), tabela)
            for k, v in enumerate((ind.da, ind.aa, ind.ale, ind.gap, ind.ins)):
                _celula(ws, linha, col_da + k, v, fonte(9, True), formato="0")
            linha += 1
    if not blocos:
        ws.row_dimensions[linha].height = ALTURA_LINHA
        _mesclar(ws, linha, 1, linha, ultima_col, "Nenhum funcionário cadastrado.", fonte(9, False, COR_CINZA_TEXTO))
        tipos[linha] = "func"
        linha += 1

    for r in (linha,):
        ws.row_dimensions[r].height = 8
        tipos[r] = "rodape"
    linha += 1

    # Local e data por extenso (à esquerda) e legenda (à direita)
    c_leg = ultima_col - 15
    _linha_local_data(ws, linha, c_leg - 2, fechamento, emissao, tipos)
    itens = [
        {"simbolo": c, "texto": descricoes.get(c, ""),
         "extra": "1" if tabela[c].valor is not None else "---",
         "fundo": cores.get(c, ("", ""))[0] or None,
         "cor": (cores.get(c, ("", ""))[1] or None)}
        for c in (x.codigo for x in cadastro)
    ]
    for it in itens:                      # AUS: o símbolo precisa ser legível no quadro da legenda
        if it["simbolo"] == "AUS":
            it["cor"] = "FFFFFF"
    proxima = _legenda(ws, linha, c_leg, ultima_col, ("Leg", "Período de serviço", "AA"),
                       itens, True, tipos)
    linha = proxima + 1
    ws.row_dimensions[linha - 1].height = 8
    tipos[linha - 1] = "rodape"
    linha = _assinaturas(ws, linha, larguras, fechamento, tipos)
    ultima_linha = linha - 1

    quebras = _quebras_de_pagina(ws, tipos, primeira_de_dados, ultima_linha, larguras)
    _configurar_impressao(ws, fechamento, ultima_col, ultima_linha, quebras)
    return _bytes(wb)


# ---------------------------------------------------------------------------
# Planilha 2: Controle de Direito a Folga Mensal
# ---------------------------------------------------------------------------
COLUNAS_FOLGA = [
    ("CONT.\nINÍCIO", 7), ("PEND.\nINÍCIO", 7), ("14º SERVIÇO\nEM", 10),
    ("FOLGA DISPONÍVEL\nDESDE", 13), ("AM USADA\nEM", 10),
    ("CONT.\nFINAL", 7), ("PEND.\nFINAL", 7), ("OBSERVAÇÕES", 36),
]


def _celula_folga(r, codigo: str, data: date, cores) -> tuple:
    """(valor, fundo, cor da fonte, negrito, itálico) de um dia na planilha de folga."""
    if codigo == "2":
        if data in r.direitos_surgidos:
            return 14, COR_DIREITO, PRETO, True, False
        return r.contador_por_dia[data], None, PRETO, False, False
    if codigo == "AM":
        if data in r.folgas_usadas:
            return "AM", COR_AM_USADA, "C00000", True, False
        return "AM", COR_AM_SEM_DIREITO, "FFFFFF", True, False
    if codigo in ("0", "1"):
        return int(codigo), COR_NEUTRO, COR_CINZA_TEXTO, False, True
    if codigo == "AUS":
        return "AUS", PRETO, PRETO, False, False
    if codigo in ("F", "CV"):
        return codigo, cores.get(codigo, ("", ""))[0] or None, PRETO, False, False
    if codigo:
        return codigo, None, COR_CINZA_TEXTO, False, False
    return None, None, PRETO, False, False


def gerar_folga_xlsx(fechamento: FechamentoMes, emissao: date | None = None) -> bytes:
    ano, mes = fechamento.ano, fechamento.mes
    emissao = emissao or timezone.localdate()
    n = dias_no_mes(ano, mes)
    blocos = montar_folga(ano, mes)
    cores = _cores_dos_codigos()

    wb, ws = _nova_planilha("Direito a Folga", f"Direito a Folga Mensal {mes:02d}/{ano}")
    col_dia1 = 3
    col_resumo = col_dia1 + n
    ultima_col = col_resumo + len(COLUNAS_FOLGA) - 1
    larguras = [LARGURA_RE, LARGURA_NOME] + [LARGURA_DIA] * n + [w for _, w in COLUNAS_FOLGA]
    for c, w in enumerate(larguras, start=1):
        ws.column_dimensions[L(c)].width = w

    _cabecalho_documento(ws, "CONTROLE DE DIREITO A FOLGA MENSAL", fechamento, ultima_col,
                         fim_bloco=col_resumo - 1)
    _cabecalho_dias(ws, ano, mes, n, col_dia1)
    _mesclar(ws, 5, 1, 7, 1, "R.E", fonte(10, True))
    _mesclar(ws, 5, 2, 7, 2, "POSTO/GRAD/NOME", fonte(10, True))
    for k, (titulo, _) in enumerate(COLUNAS_FOLGA):
        _mesclar(ws, 5, col_resumo + k, 7, col_resumo + k, titulo, fonte(8, True), COR_INDICE)

    tipos: dict[int, str] = {}
    linha = LINHAS_CABECALHO + 1
    primeira_de_dados = linha
    for bloco in blocos:
        _faixa_equipe(ws, linha, bloco.sigla, ultima_col)
        tipos[linha] = "equipe"
        linha += 1
        for item in bloco.linhas:
            a, f = item.apuracao, item.apuracao.funcionario
            r = a.resultado
            ws.row_dimensions[linha].height = ALTURA_LINHA
            tipos[linha] = "func"
            _celula(ws, linha, 1, f.re, fonte(9), formato="@")
            _celula(ws, linha, 2, f"{f.posto_graduacao} {f.nome}", fonte(9), alinhamento=ESQUERDA)
            disponiveis = set(r.direitos_a_partir_de)
            if r.estado_inicial.pendentes > 0:
                disponiveis.add(r.inicio_mes)
            for d, codigo in enumerate(item.codigos, start=1):
                data = date(ano, mes, d)
                valor, fundo, cor, negrito, italico = _celula_folga(r, codigo, data, cores)
                if fundo is None:
                    if data in disponiveis:
                        fundo, negrito = COR_DISPONIVEL, True
                    elif data.weekday() >= 5:
                        fundo = COR_FIM_SEMANA
                _celula(ws, linha, col_dia1 + d - 1, valor, fonte(8, negrito, cor, italico), fundo)
            resumo = [
                r.estado_inicial.contador, r.estado_inicial.pendentes,
                ", ".join(_formatar(d) for d in r.direitos_surgidos) or "-",
                ", ".join(_formatar(d) for d in sorted(disponiveis) if (d.year, d.month) == (ano, mes)) or "-",
                ", ".join(_formatar(d) for d in r.folgas_usadas) or "-",
                r.estado_final.contador, r.estado_final.pendentes,
                "; ".join(observacoes_folga(a, ano, mes, saldo_provisorio=item.saldo_provisorio)),
            ]
            for k, valor in enumerate(resumo):
                ultimo = k == len(resumo) - 1
                destaque = k == 3 and valor != "-"
                _celula(ws, linha, col_resumo + k, None if valor == "" else valor,
                        fonte(8 if ultimo else 9, destaque, PRETO),
                        COR_DISPONIVEL if destaque else None,
                        ESQUERDA if ultimo else CENTRO)
            linha += 1
    if not blocos:
        ws.row_dimensions[linha].height = ALTURA_LINHA
        _mesclar(ws, linha, 1, linha, ultima_col, "Nenhum funcionário em regime de 12h.", fonte(9, False, COR_CINZA_TEXTO))
        tipos[linha] = "func"
        linha += 1

    ws.row_dimensions[linha].height = 8
    tipos[linha] = "rodape"
    linha += 1

    c_leg = max(col_dia1 + 6, ultima_col - 27)
    _linha_local_data(ws, linha, c_leg - 2, fechamento, emissao, tipos)
    itens = [
        {"simbolo": "1 a 14", "texto": "Contagem acumulada de serviços de 12h (só o código 2 conta)"},
        {"simbolo": "14", "texto": "14º serviço cumprido: o direito à folga vale a partir do dia seguinte",
         "fundo": COR_DIREITO},
        {"simbolo": "", "texto": "Fundo verde-claro: primeiro dia em que a folga mensal já pode ser tirada",
         "fundo": COR_DISPONIVEL},
        {"simbolo": "AM", "texto": "Folga mensal usada (consumiu um direito acumulado)",
         "fundo": COR_AM_USADA, "cor": "C00000"},
        {"simbolo": "AM", "texto": "Folga mensal lançada SEM direito acumulado (conferir)",
         "fundo": COR_AM_SEM_DIREITO, "cor": "FFFFFF"},
        {"simbolo": "A DS DR", "texto": "Interrompem a contagem, mas não a zeram"},
        {"simbolo": "F LPA LTS CV", "texto": "Interrompem e zeram a contagem; AUS (preto): ausente, também zera"},
        {"simbolo": "0 1", "texto": "Serviço inferior a 12h: não conta e não interrompe",
         "fundo": COR_NEUTRO, "cor": COR_CINZA_TEXTO},
    ]
    efeitos = {"SOMA": "Contam como serviço de 12h",
               "PAUSA": "Interrompem a contagem, mas não a zeram",
               "ZERA": "Interrompem e zeram a contagem",
               "NENHUM": "Não contam e não interrompem a contagem"}
    novos = [c for c in CodigoLancamento.objects.all() if c.codigo not in TABELA_PADRAO]
    for efeito, texto in efeitos.items():
        grupo = [c for c in novos if c.efeito_contador == efeito]
        if grupo:
            itens.append({"simbolo": " ".join(c.codigo for c in grupo),
                          "texto": f"{texto} ({'; '.join(c.descricao for c in grupo)})"})
    linha = _legenda(ws, linha, c_leg, ultima_col, ("Símbolo", "Significado", None),
                     itens, False, tipos, larg_simbolo=4)
    ws.row_dimensions[linha].height = 8
    tipos[linha] = "rodape"
    linha += 1
    linha = _assinaturas(ws, linha, larguras, fechamento, tipos)
    ultima_linha = linha - 1

    quebras = _quebras_de_pagina(ws, tipos, primeira_de_dados, ultima_linha, larguras)
    _configurar_impressao(ws, fechamento, ultima_col, ultima_linha, quebras)
    return _bytes(wb)


# ---------------------------------------------------------------------------
# CSV (separador ';', UTF-8 com BOM: abre com acentos corretos no Excel em português)
# ---------------------------------------------------------------------------
def _seguro_csv(valor):
    """Impede injeção de fórmulas: texto que começa com = + - @ vira texto literal."""
    if isinstance(valor, str) and valor[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + valor
    return valor


def _csv_bytes(cabecalho: list, linhas: list[list]) -> bytes:
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    escritor.writerow(cabecalho)
    for linha in linhas:
        escritor.writerow([_seguro_csv(v) for v in linha])
    return ("\ufeff" + saida.getvalue()).encode("utf-8")


def gerar_frequencia_csv(fechamento: FechamentoMes) -> bytes:
    ano, mes = fechamento.ano, fechamento.mes
    n = dias_no_mes(ano, mes)
    cabecalho = ["EQUIPE", "R.E", "POSTO/GRADUAÇÃO", "NOME"] + [str(d) for d in range(1, n + 1)] \
        + ["D.A", "A.A", "ALE", "GAP", "INS"]
    linhas = []
    tabela = tabela_codigos()
    for bloco in montar_frequencia(ano, mes):
        for item in bloco.linhas:
            f = item.funcionario
            ind = calcular_indices(ano, mes, _mapa_de_datas(ano, mes, item.codigos), tabela)
            linhas.append([bloco.sigla, f.re, f.posto_graduacao, f.nome, *item.codigos,
                           ind.da, ind.aa, ind.ale, ind.gap, ind.ins])
    return _csv_bytes(cabecalho, linhas)


def gerar_folga_csv(fechamento: FechamentoMes) -> bytes:
    ano, mes = fechamento.ano, fechamento.mes
    cabecalho = ["EQUIPE", "R.E", "POSTO/GRADUAÇÃO", "NOME", "CONTADOR INICIAL", "PENDENTES INICIAIS",
                 "14º SERVIÇO EM", "FOLGA DISPONÍVEL DESDE", "AM USADA EM",
                 "CONTADOR FINAL", "PENDENTES FINAIS", "OBSERVAÇÕES"]
    linhas = []
    for bloco in montar_folga(ano, mes):
        for item in bloco.linhas:
            a = item.apuracao
            f, r = a.funcionario, a.resultado
            disponiveis = set(r.direitos_a_partir_de)
            if r.estado_inicial.pendentes > 0:
                disponiveis.add(r.inicio_mes)
            linhas.append([
                bloco.sigla, f.re, f.posto_graduacao, f.nome,
                r.estado_inicial.contador, r.estado_inicial.pendentes,
                ", ".join(_formatar(d, True) for d in r.direitos_surgidos),
                ", ".join(_formatar(d, True) for d in sorted(disponiveis) if (d.year, d.month) == (ano, mes)),
                ", ".join(_formatar(d, True) for d in r.folgas_usadas),
                r.estado_final.contador, r.estado_final.pendentes,
                "; ".join(observacoes_folga(a, ano, mes, completo=True,
                                            saldo_provisorio=item.saldo_provisorio)),
            ])
    return _csv_bytes(cabecalho, linhas)
