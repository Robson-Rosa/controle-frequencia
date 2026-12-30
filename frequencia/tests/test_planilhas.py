import io
import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest
from django.core.management import call_command
from openpyxl import load_workbook

from frequencia import planilhas
from frequencia.models import (
    Equipe,
    FechamentoMes,
    Funcionario,
    Lancamento,
    SaldoFolga,
)
from frequencia.regras import calcular_indices

from .helpers import criar_usuario, entrar

pytestmark = pytest.mark.django_db

REFERENCIA = json.loads(
    (Path(__file__).parent / "dados" / "jan2026_referencia.json").read_text(encoding="utf-8"))
EMISSAO = date(2026, 12, 21)          # segunda-feira
SIGLAS_ESPERADAS = ["A", "B", "C", "D", "INT A/B", "INT C/D", "RPM",
                    "ADMINISTRATIVO", "ESCOLAR", "AGREG.", "LTS"]
USA_SOFFICE = shutil.which("soffice") is not None


@pytest.fixture(autouse=True)
def base():
    call_command("loaddata", "equipes", "codigos", verbosity=0)
    call_command("criar_perfis", verbosity=0)


def carregar_referencia(ano=2026, mes=1):
    for i, l in enumerate(REFERENCIA):
        f = Funcionario.objects.create(
            re=l["re"], posto_graduacao="Sd PM", nome=l["nome"],
            equipe=Equipe.objects.get(nome=l["equipe"]), ordem=i)
        for d, c in enumerate(l["codigos"], start=1):
            if c:
                Lancamento.objects.create(funcionario=f, data=date(ano, mes, d), codigo_id=c)
        if l["contador_inicial"] or l["pendentes_iniciais"]:
            SaldoFolga.objects.create(funcionario=f, ano=2025, mes=12,
                                      contador_final=l["contador_inicial"],
                                      pendentes_finais=l["pendentes_iniciais"])


@pytest.fixture
def mes_jan():
    return FechamentoMes.objects.create(
        ano=2026, mes=1, opm="Unidade Exemplo / Seção 1", cod_opm="000000000",
        local="Quartel em Cotia",
        elaborador_nome="ELABORADORA TESTE", elaborador_funcao="Cb PM - Aux. P/1",
        conferente_nome="CONFERENTE TESTE", conferente_funcao="2º Sgt PM - Enc ADM",
        comandante_nome="COMANDANTE TESTE", comandante_funcao="Comandante da 3ª Cia")


@pytest.fixture
def referencia(mes_jan):
    carregar_referencia()
    return mes_jan


def abrir(xlsx: bytes, **kw):
    return load_workbook(io.BytesIO(xlsx), **kw)


def linhas_por_re(ws):
    """R.E -> número da linha (só linhas de funcionário: R.E na coluna A)."""
    achados = {}
    for r in range(planilhas.LINHAS_CABECALHO + 1, ws.max_row + 1):
        v = ws.cell(r, 1).value
        if isinstance(v, str) and "-" in v and ws.cell(r, 2).value and not ws.cell(r, 1).fill.fgColor.rgb.endswith(planilhas.COR_EQUIPE):
            achados[v] = r
    return achados


def cabecalho_coluna(ws, texto):
    """Número da coluna cujo cabeçalho (linha 5) contém o texto."""
    for c in range(1, ws.max_column + 1):
        v = ws.cell(5, c).value
        if isinstance(v, str) and texto in v.replace("\n", " "):
            return c
    raise AssertionError(f"coluna '{texto}' não encontrada")


def recalcular(xlsx: bytes, tmp_path):
    """Abre no LibreOffice (recalcula as fórmulas) e devolve o arquivo com os valores."""
    entrada = tmp_path / "entrada.xlsx"
    entrada.write_bytes(xlsx)
    saida = tmp_path / "saida"
    saida.mkdir()
    subprocess.run(
        ["soffice", f"-env:UserInstallation=file://{tmp_path}/perfil_lo", "--headless",
         "--convert-to", "xlsx", "--outdir", str(saida), str(entrada)],
        check=True, capture_output=True, timeout=180)
    return load_workbook(saida / "entrada.xlsx", data_only=True)


# ===========================================================================
# Controle de Frequência (XLSX)
# ===========================================================================
def test_frequencia_estrutura_e_cabecalho(referencia):
    wb = abrir(planilhas.gerar_frequencia_xlsx(referencia, EMISSAO))
    ws = wb.active
    assert ws.title == "Frequência"
    assert ws["A1"].value == "CONTROLE DE FREQUÊNCIA"
    textos = {c.value for row in ws.iter_rows(min_row=1, max_row=7) for c in row if c.value is not None}
    assert {"OPM", "CÓD OPM", "MÊS/ANO", "Unidade Exemplo / Seção 1", "jan/26",
            "R.E", "POSTO/GRAD/NOME", "D.A", "A.A", "ALE", "GAP", "INS"} <= textos
    digitos = [c.value for c in ws[3] if isinstance(c.value, str) and len(c.value) == 1]
    assert "".join(digitos) == "000000000"            # CÓD OPM: um dígito por caixa


def test_frequencia_dias_e_dias_da_semana(referencia):
    ws = abrir(planilhas.gerar_frequencia_xlsx(referencia, EMISSAO)).active
    assert [ws.cell(6, c).value for c in range(3, 34)] == list(range(1, 32))
    assert [ws.cell(7, c).value for c in range(3, 8)] == ["QUI", "SEX", "SÁB", "DOM", "SEG"]
    assert ws.cell(6, 5).fill.fgColor.rgb.endswith("D9D9D9")        # sábado em cinza
    assert not ws.cell(6, 3).fill.fgColor.rgb.endswith("D9D9D9")    # quinta sem cor


def test_frequencia_equipes_em_faixas_na_ordem_certa(referencia):
    ws = abrir(planilhas.gerar_frequencia_xlsx(referencia, EMISSAO)).active
    faixas = [ws.cell(r, 2).value for r in range(8, ws.max_row + 1)
              if ws.cell(r, 2).fill.fgColor.rgb.endswith(planilhas.COR_EQUIPE) and ws.cell(r, 1).value is None
              and ws.cell(r, 2).value in SIGLAS_ESPERADAS]
    assert faixas == SIGLAS_ESPERADAS


def test_frequencia_todos_os_funcionarios_com_re_como_texto(referencia):
    ws = abrir(planilhas.gerar_frequencia_xlsx(referencia, EMISSAO)).active
    linhas = linhas_por_re(ws)
    assert len(linhas) == 23
    assert "900018-0" in linhas                       # zero à esquerda preservado
    r = linhas["900005-3"]
    assert ws.cell(r, 1).number_format == "@"
    assert ws.cell(r, 2).value == "Sd PM SERVIDOR TESTE 05"


def test_frequencia_cores_dos_codigos(referencia):
    ws = abrir(planilhas.gerar_frequencia_xlsx(referencia, EMISSAO)).active
    linhas = linhas_por_re(ws)
    ferias = ws.cell(linhas["900014-5"], 3)           # SERVIDOR TESTE 14: férias o mês todo
    assert ferias.value == "F" and ferias.fill.fgColor.rgb.endswith("FFFF00")
    ausente = ws.cell(linhas["900010-A"], 3)          # SERVIDOR TESTE 10: ausente (célula preta)
    assert ausente.fill.fgColor.rgb.endswith("000000") and ausente.font.color.rgb.endswith("000000")
    folga_mensal = ws.cell(linhas["900005-3"], 33)    # SERVIDOR TESTE 05: AM no dia 31
    assert folga_mensal.value == "AM" and folga_mensal.font.color.rgb.endswith("FF0000")
    assert ws.cell(linhas["900005-3"], 4).value == 2  # números gravados como número


def test_frequencia_indices_sao_numeros_gravados_e_nao_formulas(referencia):
    """Valores fixos aparecem em qualquer visualizador (nem todos recalculam fórmulas)."""
    ws = abrir(planilhas.gerar_frequencia_xlsx(referencia, EMISSAO)).active
    r = linhas_por_re(ws)["900005-3"]
    indices = [ws.cell(r, c) for c in range(34, 39)]
    assert all(c.data_type == "n" and isinstance(c.value, int) for c in indices)
    assert not [c for row in ws.iter_rows() for c in row if c.data_type == "f"]


def test_codigo_novo_entra_nos_indices_e_na_legenda_da_planilha(mes_jan):
    from frequencia.models import CodigoLancamento
    CodigoLancamento.objects.create(codigo="3", descricao="Serviço de 24h", valor_servico=3,
                                    efeito_contador="NENHUM", ordem=50)
    CodigoLancamento.objects.create(codigo="TRE", descricao="Treinamento", efeito_contador="PAUSA", ordem=51)
    f = Funcionario.objects.create(re="900005-3", posto_graduacao="Sd PM", nome="Ana",
                                   equipe=Equipe.objects.get(nome="A"))
    for d, c in {1: "3", 2: "TRE", 3: "2"}.items():
        Lancamento.objects.create(funcionario=f, data=date(2026, 1, d), codigo_id=c)
    ws = abrir(planilhas.gerar_frequencia_xlsx(mes_jan, EMISSAO)).active
    r = linhas_por_re(ws)["900005-3"]
    assert [ws.cell(r, c).value for c in (3, 4, 5)] == [3, "TRE", 2]
    assert [ws.cell(r, c).value for c in range(34, 39)] == [5, 2, 31, 31, 31]
    textos = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
    assert "TRE" in textos and "Treinamento" in textos and "Serviço de 24h" in textos
    ws2 = abrir(planilhas.gerar_folga_xlsx(mes_jan, EMISSAO)).active
    textos2 = [c.value for row in ws2.iter_rows() for c in row if isinstance(c.value, str)]
    assert any("Treinamento" in t for t in textos2)
    assert b"TRE" in planilhas.gerar_frequencia_csv(mes_jan)


def test_frequencia_local_data_por_extenso_e_assinaturas(referencia):
    ws = abrir(planilhas.gerar_frequencia_xlsx(referencia, EMISSAO)).active
    textos = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
    assert "Quartel em Cotia, segunda-feira, 21 de dezembro de 2026" in textos
    for esperado in ["ELABORADOR", "CONFERÊNCIA", "COMANDANTE", "ELABORADORA TESTE", "CONFERENTE TESTE",
                     "COMANDANTE TESTE", "Cb PM - Aux. P/1", "2º Sgt PM - Enc ADM", "Comandante da 3ª Cia"]:
        assert esperado in textos
    assert "Período de serviço" in textos and "Licença para tratamento de saúde" in textos


def test_frequencia_impressao(referencia):
    ws = abrir(planilhas.gerar_frequencia_xlsx(referencia, EMISSAO)).active
    assert ws.page_setup.orientation == "landscape"
    assert ws.page_setup.fitToWidth == 1 and ws.sheet_properties.pageSetUpPr.fitToPage
    assert ws.print_title_rows == "$1:$7"
    assert ws.freeze_panes == "C8"
    assert ws.oddFooter.left.text == "Situação do mês: Aberto"
    assert "&P" in ws.oddFooter.center.text


def test_codigo_opm_longo_nao_quebra_o_layout(mes_jan):
    FechamentoMes.objects.filter(pk=mes_jan.pk).update(cod_opm="000000000123456")
    mes_jan.refresh_from_db()
    ws = abrir(planilhas.gerar_frequencia_xlsx(mes_jan, EMISSAO)).active
    assert "000000000123456" in [c.value for c in ws[3]]


@pytest.mark.parametrize("ano,mes,dias", [(2026, 2, 28), (2026, 4, 30), (2026, 1, 31), (2028, 2, 29)])
def test_frequencia_funciona_com_qualquer_quantidade_de_dias(ano, mes, dias):
    f = Funcionario.objects.create(re="900005-3", posto_graduacao="Sd PM", nome="Ana",
                                   equipe=Equipe.objects.get(nome="A"))
    Lancamento.objects.create(funcionario=f, data=date(ano, mes, 1), codigo_id="2")
    fech = FechamentoMes.objects.create(ano=ano, mes=mes)
    ws = abrir(planilhas.gerar_frequencia_xlsx(fech, EMISSAO)).active
    assert [ws.cell(6, c).value for c in range(3, 3 + dias)] == list(range(1, dias + 1))
    assert ws.cell(6, 3 + dias).value is None                       # nada além do último dia
    assert ws.cell(5, 3 + dias).value == "D.A"
    r = linhas_por_re(ws)["900005-3"]
    assert ws.cell(r, 3 + dias).value == 2                          # D.A de um serviço de 12h


def test_frequencia_equipe_sem_funcionario_nao_aparece_e_inativo_so_com_lancamento(mes_jan):
    ativo = Funcionario.objects.create(re="900005-3", posto_graduacao="Sd PM", nome="Ana",
                                       equipe=Equipe.objects.get(nome="A"))
    Funcionario.objects.create(re="200555-3", posto_graduacao="Sd PM", nome="Inativo",
                               equipe=Equipe.objects.get(nome="B"), ativo=False)
    ws = abrir(planilhas.gerar_frequencia_xlsx(mes_jan, EMISSAO)).active
    textos = [c.value for row in ws.iter_rows(min_row=8) for c in row if isinstance(c.value, str)]
    assert "A" in textos and "INACTIVO" not in textos and "B" not in textos
    assert list(linhas_por_re(ws)) == ["900005-3"]
    Lancamento.objects.create(funcionario=Funcionario.objects.get(re="200555-3"),
                              data=date(2026, 1, 3), codigo_id="2")
    ws = abrir(planilhas.gerar_frequencia_xlsx(mes_jan, EMISSAO)).active
    assert set(linhas_por_re(ws)) == {"900005-3", "200555-3"}


def test_frequencia_sem_funcionarios_gera_planilha_valida(mes_jan):
    ws = abrir(planilhas.gerar_frequencia_xlsx(mes_jan, EMISSAO)).active
    textos = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
    assert "Nenhum funcionário cadastrado." in textos


# ---------------- segurança: injeção de fórmulas ----------------
def test_texto_digitado_nunca_vira_formula_no_xlsx(mes_jan):
    FechamentoMes.objects.filter(pk=mes_jan.pk).update(
        opm='=HYPERLINK("http://mal.example","x")', local="=1+1",
        elaborador_nome="=cmd|' /C calc'!A0", conferente_funcao="=SUM(1,1)")
    mes_jan.refresh_from_db()
    Funcionario.objects.create(re="900005-3", posto_graduacao="=1+1", nome="=1+1",
                               equipe=Equipe.objects.get(nome="A"))
    for gerar in (planilhas.gerar_frequencia_xlsx, planilhas.gerar_folga_xlsx):
        ws = abrir(gerar(mes_jan, EMISSAO)).active
        formulas = [c for row in ws.iter_rows() for c in row if c.data_type == "f"]
        assert formulas == []            # o sistema não grava nenhuma fórmula
        textos = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
        assert '=HYPERLINK("http://mal.example","x")' in textos and "=1+1 =1+1" in textos


# ---------------- paginação ----------------
def test_quebras_nao_separam_faixa_de_equipe_nem_o_rodape(mes_jan):
    equipes = list(Equipe.objects.all())
    for i in range(90):
        Funcionario.objects.create(re=f"{100000 + i}-1", posto_graduacao="Sd PM", nome=f"F{i}",
                                   equipe=equipes[i % len(equipes)], ordem=i)
    ws = abrir(planilhas.gerar_frequencia_xlsx(mes_jan, EMISSAO)).active
    quebras = sorted(b.id for b in ws.row_breaks.brk)
    assert len(quebras) >= 2
    for b in quebras:
        # a linha antes da quebra nunca é uma faixa de equipe (ficaria sozinha no fim da página)
        assert not ws.cell(b, 2).fill.fgColor.rgb.endswith(planilhas.COR_EQUIPE), b
    linha_data = next(r for r in range(8, ws.max_row + 1)
                      if "dezembro de 2026" in str(ws.cell(r, 1).value))
    assert not [b for b in quebras if linha_data <= b < ws.max_row]    # rodapé inteiro na mesma página


# ===========================================================================
# Recalculando no LibreOffice: índices do Excel == motor de regras
# ===========================================================================
@pytest.mark.skipif(not USA_SOFFICE, reason="LibreOffice não instalado")
def test_indices_calculados_pelo_excel_batem_com_o_motor(referencia, tmp_path):
    wb = recalcular(planilhas.gerar_frequencia_xlsx(referencia, EMISSAO), tmp_path)
    ws = wb.active
    linhas = linhas_por_re(ws)
    for l in REFERENCIA:
        r = linhas[l["re"]]
        lido = [ws.cell(r, c).value for c in range(34, 39)]
        assert lido == [l["da"], l["aa"], l["ale"], l["gap"], l["ins"]], l["nome"]


@pytest.mark.skipif(not USA_SOFFICE, reason="LibreOffice não instalado")
def test_indices_com_dias_em_branco_e_mes_de_28_dias(tmp_path):
    f = Funcionario.objects.create(re="900005-3", posto_graduacao="Sd PM", nome="Ana",
                                   equipe=Equipe.objects.get(nome="A"))
    mapa = {1: "2", 2: "1", 5: "0", 9: "CV", 10: "CV", 20: "AUS", 21: "AUS", 22: "F", 23: "LTS", 28: "2"}
    for d, c in mapa.items():
        Lancamento.objects.create(funcionario=f, data=date(2026, 2, d), codigo_id=c)
    fech = FechamentoMes.objects.create(ano=2026, mes=2)
    ws = recalcular(planilhas.gerar_frequencia_xlsx(fech, EMISSAO), tmp_path).active
    r = linhas_por_re(ws)["900005-3"]
    esperado = calcular_indices(2026, 2, {date(2026, 2, d): c for d, c in mapa.items()})
    lido = [ws.cell(r, c).value for c in range(31, 36)]
    assert lido == [esperado.da, esperado.aa, esperado.ale, esperado.gap, esperado.ins]
    assert lido == [5, 4, 24, 26, 26]    # D.A = 2+1+0+2; A.A = 4; ALE = 28-2 AUS-2 CV; GAP = 28-2 AUS


# ===========================================================================
# Controle de Direito a Folga Mensal (XLSX)
# ===========================================================================
def test_folga_so_equipes_de_12h_na_ordem(referencia):
    ws = abrir(planilhas.gerar_folga_xlsx(referencia, EMISSAO)).active
    assert ws["A1"].value == "CONTROLE DE DIREITO A FOLGA MENSAL"
    esperados = {l["re"] for l in REFERENCIA if l["regime_12h"]}
    assert set(linhas_por_re(ws)) == esperados and len(esperados) == 16
    faixas = [ws.cell(r, 2).value for r in range(8, ws.max_row + 1)
              if ws.cell(r, 2).fill.fgColor.rgb.endswith(planilhas.COR_EQUIPE) and ws.cell(r, 1).value is None
              and ws.cell(r, 2).value in SIGLAS_ESPERADAS]
    assert faixas == ["A", "B", "C", "D", "INT A/B", "INT C/D", "RPM"]


def test_folga_resumo_bate_com_a_referencia(referencia):
    ws = abrir(planilhas.gerar_folga_xlsx(referencia, EMISSAO)).active
    linhas = linhas_por_re(ws)
    c_ini, c_pend_ini = cabecalho_coluna(ws, "CONT. INÍCIO"), cabecalho_coluna(ws, "PEND. INÍCIO")
    c_14, c_disp = cabecalho_coluna(ws, "14º SERVIÇO"), cabecalho_coluna(ws, "DISPONÍVEL")
    c_am = cabecalho_coluna(ws, "AM USADA")
    c_fim, c_pend_fim = cabecalho_coluna(ws, "CONT. FINAL"), cabecalho_coluna(ws, "PEND. FINAL")
    for l in REFERENCIA:
        if not l["regime_12h"]:
            continue
        r = linhas[l["re"]]
        esperado_disp = f"{l['disponivel_desde']:02d}/01" if l["disponivel_desde"] else "-"
        if l["pendentes_iniciais"] and l["disponivel_desde"] == 1:
            esperado_disp = "01/01"
        assert ws.cell(r, c_disp).value.split(",")[0] == esperado_disp, l["nome"]
        assert ws.cell(r, c_ini).value == l["contador_inicial"], l["nome"]
        assert ws.cell(r, c_pend_ini).value == l["pendentes_iniciais"], l["nome"]
        assert ws.cell(r, c_fim).value == l["contador_final"], l["nome"]
        assert ws.cell(r, c_pend_fim).value == l["pendentes_finais"], l["nome"]
        usadas = ", ".join(f"{d:02d}/01" for d in l["folgas_usadas"]) or "-"
        assert ws.cell(r, c_am).value == usadas, l["nome"]


def test_folga_contagem_dia_a_dia_e_destaques(referencia):
    ws = abrir(planilhas.gerar_folga_xlsx(referencia, EMISSAO)).active
    linhas = linhas_por_re(ws)
    virim = linhas["900005-3"]                       # serviços nos dias 2,6,8,...; 14º no dia 30; AM no dia 31
    assert ws.cell(virim, 4).value == 1 and ws.cell(virim, 8).value == 2   # contagem acumulada
    assert ws.cell(virim, 32).value == 14 and ws.cell(virim, 32).fill.fgColor.rgb.endswith(planilhas.COR_DIREITO)
    assert ws.cell(virim, 33).value == "AM"                                 # dia 31
    assert ws.cell(virim, 33).fill.fgColor.rgb.endswith(planilhas.COR_AM_USADA)
    bernardo = linhas["900009-2"]                    # vem com 1 direito pendente do mês anterior
    assert ws.cell(bernardo, 3).fill.fgColor.rgb.endswith(planilhas.COR_DISPONIVEL)   # disponível desde o dia 1
    assert ws.cell(bernardo, 7).value == "AM"


def test_folga_am_sem_direito_e_destacada_e_observada(mes_jan):
    f = Funcionario.objects.create(re="900005-3", posto_graduacao="Sd PM", nome="Ana",
                                   equipe=Equipe.objects.get(nome="A"))
    SaldoFolga.objects.create(funcionario=f, ano=2025, mes=12, contador_final=0, pendentes_finais=0)
    Lancamento.objects.create(funcionario=f, data=date(2026, 1, 5), codigo_id="AM")
    ws = abrir(planilhas.gerar_folga_xlsx(mes_jan, EMISSAO)).active
    r = linhas_por_re(ws)["900005-3"]
    assert ws.cell(r, 7).fill.fgColor.rgb.endswith(planilhas.COR_AM_SEM_DIREITO)
    obs = ws.cell(r, cabecalho_coluna(ws, "OBSERVAÇÕES")).value
    assert "AM sem direito em 05/01" in obs and "sem saldo" not in obs


def test_folga_14o_servico_no_ultimo_dia_aponta_o_mes_seguinte(mes_jan):
    f = Funcionario.objects.create(re="900005-3", posto_graduacao="Sd PM", nome="Ana",
                                   equipe=Equipe.objects.get(nome="A"))
    SaldoFolga.objects.create(funcionario=f, ano=2025, mes=12, contador_final=0, pendentes_finais=0)
    for d in range(18, 32):
        Lancamento.objects.create(funcionario=f, data=date(2026, 1, d), codigo_id="2")
    ws = abrir(planilhas.gerar_folga_xlsx(mes_jan, EMISSAO)).active
    r = linhas_por_re(ws)["900005-3"]
    assert ws.cell(r, cabecalho_coluna(ws, "DISPONÍVEL")).value == "-"
    assert ws.cell(r, cabecalho_coluna(ws, "14º SERVIÇO")).value == "31/01"
    assert ws.cell(r, cabecalho_coluna(ws, "PEND. FINAL")).value == 1
    assert "novo direito a partir de 01/02" in ws.cell(r, cabecalho_coluna(ws, "OBSERVAÇÕES")).value


def test_folga_nao_grava_nada_no_banco(referencia):
    antes = SaldoFolga.objects.count()
    planilhas.gerar_folga_xlsx(referencia, EMISSAO)
    planilhas.gerar_folga_csv(referencia)
    assert SaldoFolga.objects.count() == antes


def test_folga_sem_equipes_12h_gera_planilha_valida(mes_jan):
    ws = abrir(planilhas.gerar_folga_xlsx(mes_jan, EMISSAO)).active
    textos = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
    assert "Nenhum funcionário em regime de 12h." in textos


# ===========================================================================
# CSV
# ===========================================================================
def test_csv_frequencia(referencia):
    bruto = planilhas.gerar_frequencia_csv(referencia)
    assert bruto.startswith("\ufeff".encode("utf-8"))
    linhas = bruto.decode("utf-8-sig").split("\r\n")
    cabecalho = linhas[0].split(";")
    assert cabecalho[:4] == ["EQUIPE", "R.E", "POSTO/GRADUAÇÃO", "NOME"] and cabecalho[-5:] == ["D.A", "A.A", "ALE", "GAP", "INS"]
    assert len(cabecalho) == 4 + 31 + 5
    virim = next(l.split(";") for l in linhas if "900005-3" in l)
    assert virim[0] == "A" and virim[-5:] == ["28", "14", "31", "31", "31"]
    assert virim[4 + 30] == "AM"
    assert len([l for l in linhas[1:] if l]) == 23


def test_csv_folga(referencia):
    linhas = planilhas.gerar_folga_csv(referencia).decode("utf-8-sig").split("\r\n")
    assert linhas[0].split(";")[:4] == ["EQUIPE", "R.E", "POSTO/GRADUAÇÃO", "NOME"]
    bernardo = next(l.split(";") for l in linhas if "900009-2" in l)
    assert bernardo[4:] == ["1", "1", "30/01/2026", "01/01/2026, 31/01/2026", "05/01/2026", "0", "1", ""] or \
        bernardo[4:8] == ["1", "1", "30/01/2026", "01/01/2026, 31/01/2026"]
    assert len([l for l in linhas[1:] if l]) == 16


def test_csv_nao_permite_injecao_de_formulas(mes_jan):
    Funcionario.objects.create(re="900005-3", posto_graduacao="@SOMA", nome="=1+1",
                               equipe=Equipe.objects.get(nome="A"))
    for gerar in (planilhas.gerar_frequencia_csv, planilhas.gerar_folga_csv):
        texto = gerar(mes_jan).decode("utf-8-sig")
        assert "'=1+1" in texto and "'@SOMA" in texto
        assert ";=1+1" not in texto and ";@SOMA" not in texto


# ===========================================================================
# Telas de download
# ===========================================================================
URL = "/frequencia/2026/1/planilha/{tipo}.{formato}"


@pytest.mark.parametrize("tipo,formato", [("frequencia", "xlsx"), ("frequencia", "csv"),
                                          ("folga", "xlsx"), ("folga", "csv")])
def test_anonimo_vai_para_o_login(client, referencia, tipo, formato):
    resp = client.get(URL.format(tipo=tipo, formato=formato))
    assert resp.status_code == 302 and "/account/login/" in resp.url


@pytest.mark.parametrize("perfil", ["Elaborador", "Conferente", "Comandante"])
def test_perfis_com_permissao_baixam(client, referencia, perfil):
    entrar(client, criar_usuario("u", perfil))
    resp = client.get(URL.format(tipo="frequencia", formato="xlsx"))
    assert resp.status_code == 200
    assert resp["Content-Type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert resp["Content-Disposition"] == 'attachment; filename="controle_frequencia_2026-01.xlsx"'
    assert resp["Cache-Control"] == "no-store"
    assert abrir(resp.content).active["A1"].value == "CONTROLE DE FREQUÊNCIA"


def test_download_dos_quatro_formatos(client, referencia):
    entrar(client, criar_usuario("elab", "Elaborador"))
    esperado = {
        ("frequencia", "xlsx"): ("controle_frequencia_2026-01.xlsx", "spreadsheetml"),
        ("frequencia", "csv"): ("controle_frequencia_2026-01.csv", "text/csv"),
        ("folga", "xlsx"): ("direito_folga_mensal_2026-01.xlsx", "spreadsheetml"),
        ("folga", "csv"): ("direito_folga_mensal_2026-01.csv", "text/csv"),
    }
    for (tipo, formato), (nome, mime) in esperado.items():
        resp = client.get(URL.format(tipo=tipo, formato=formato))
        assert resp.status_code == 200, (tipo, formato)
        assert nome in resp["Content-Disposition"] and mime in resp["Content-Type"]


def test_administrador_nao_baixa_planilhas(client, referencia):
    entrar(client, criar_usuario("adm", "Administrador"))
    assert client.get(URL.format(tipo="frequencia", formato="xlsx")).status_code == 403


def test_mes_inexistente_e_tipo_desconhecido(client, referencia):
    entrar(client, criar_usuario("elab", "Elaborador"))
    assert client.get("/frequencia/2030/5/planilha/frequencia.xlsx").status_code == 404
    assert client.get(URL.format(tipo="outra", formato="xlsx")).status_code == 404
    assert client.get(URL.format(tipo="frequencia", formato="pdf")).status_code == 404


def test_download_so_aceita_get(client, referencia):
    entrar(client, criar_usuario("elab", "Elaborador"))
    assert client.post(URL.format(tipo="frequencia", formato="xlsx")).status_code == 405


def test_baixa_mesmo_com_mes_fechado(client, referencia):
    FechamentoMes.objects.filter(pk=referencia.pk).update(status="FECHADO")
    entrar(client, criar_usuario("cmd", "Comandante"))
    resp = client.get(URL.format(tipo="folga", formato="xlsx"))
    assert resp.status_code == 200
    assert abrir(resp.content).active.oddFooter.left.text == "Situação do mês: Fechado"


def test_links_aparecem_so_para_quem_pode_gerar(client, referencia):
    equipe = Equipe.objects.get(nome="A")
    entrar(client, criar_usuario("elab", "Elaborador"))
    html = client.get(f"/frequencia/2026/1/{equipe.id}/").content.decode()
    assert "/frequencia/2026/1/planilha/frequencia.xlsx" in html and "/planilha/folga.xlsx" in html
    assert "/frequencia/2026/1/planilha/folga.xlsx" in client.get("/frequencia/").content.decode()
    client.logout()
    entrar(client, criar_usuario("adm", "Administrador"))
    html = client.get(f"/frequencia/2026/1/{equipe.id}/").content.decode()
    assert "/planilha/" not in html
