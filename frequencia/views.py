import json
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from . import auditoria, importacao, planilhas
from . import fechamento as fluxo
from .forms import CAMPOS_CABECALHO, CabecalhoForm, NovoMesForm
from .middleware import usuario_exige_2fa
from .models import (
    CodigoLancamento,
    Equipe,
    FechamentoMes,
    Funcionario,
    Lancamento,
    MesNaoAbertoErro,
)
from .perfis import DESCRICOES
from .regras import CodigoInvalido, calcular_indices, dias_no_mes
from .servicos import tabela_codigos
from .utils import MESES, SIGLAS_DIA


@login_required
def painel(request):
    user = request.user
    contexto = {
        "perfis": list(user.groups.values_list("name", flat=True)),
        "verificado": user.is_verified(),
        "exige_2fa": usuario_exige_2fa(user),
        "permissoes": [texto for perm, texto in DESCRICOES if user.has_perm(perm)],
    }
    return render(request, "frequencia/painel.html", contexto)


# ---------------------------------------------------------------------------
# Meses (fechamentos)
# ---------------------------------------------------------------------------
@login_required
@permission_required("frequencia.view_fechamentomes", raise_exception=True)
def lista_meses(request):
    meses = [
        {"obj": f, "nome": f"{MESES[f.mes - 1].capitalize()} de {f.ano}"}
        for f in FechamentoMes.objects.all()
    ]
    return render(request, "frequencia/lista_meses.html", {"meses": meses})


@login_required
@permission_required("frequencia.add_fechamentomes", raise_exception=True)
def criar_mes(request):
    if request.method == "POST":
        form = NovoMesForm(request.POST)
        if form.is_valid():
            fechamento = form.save()
            messages.success(request, f"Mês {fechamento.referencia} criado.")
            return redirect("grade", ano=fechamento.ano, mes=fechamento.mes)
    else:
        # O cabeçalho muda a cada mês, mas costuma ser parecido: sugerimos o do último mês.
        inicial = {}
        ultimo = FechamentoMes.objects.first()
        if ultimo:
            inicial = {campo: getattr(ultimo, campo) for campo in CAMPOS_CABECALHO}
        form = NovoMesForm(initial=inicial)
    return render(request, "frequencia/formulario.html", {
        "form": form, "titulo": "Novo mês", "voltar": "meses", "salvar": "Criar mês",
    })


@login_required
@permission_required("frequencia.view_fechamentomes", raise_exception=True)
def editar_cabecalho(request, ano, mes):
    fechamento = get_object_or_404(FechamentoMes, ano=ano, mes=mes)
    pode_editar = (
        request.user.has_perm("frequencia.change_fechamentomes")
        and fechamento.edicao_liberada
    )
    if request.method == "POST":
        if not request.user.has_perm("frequencia.change_fechamentomes"):
            raise PermissionDenied
        if not fechamento.edicao_liberada:
            messages.error(request, "Este mês não está aberto: o cabeçalho não pode ser alterado.")
            return redirect("cabecalho", ano=ano, mes=mes)
        form = CabecalhoForm(request.POST, instance=fechamento)
        if form.is_valid():
            form.save()
            messages.success(request, "Cabeçalho e assinaturas salvos.")
            return redirect("grade", ano=ano, mes=mes)
    else:
        form = CabecalhoForm(instance=fechamento)
    if not pode_editar:
        for campo in form.fields.values():
            campo.disabled = True
    return render(request, "frequencia/formulario.html", {
        "form": form, "titulo": f"Cabeçalho e assinaturas: {fechamento.referencia}",
        "voltar": "grade", "voltar_args": [ano, mes],
        "salvar": "Salvar" if pode_editar else None,
        "aviso": None if pode_editar else "Somente leitura.",
    })


# ---------------------------------------------------------------------------
# Grade de lançamento
# ---------------------------------------------------------------------------
def _funcionarios_da_grade(equipe, ano, mes):
    """Ativos da equipe, mais inativos que tenham lançamentos no mês."""
    inicio, fim = date(ano, mes, 1), date(ano, mes, dias_no_mes(ano, mes))
    return list(
        Funcionario.objects.filter(equipe=equipe)
        .filter(Q(ativo=True) | Q(lancamentos__data__range=(inicio, fim)))
        .distinct()
        .order_by("ordem", "nome")
    )


def _estilo(cor):
    partes = []
    if cor and cor["fundo"]:
        partes.append(f"background:#{cor['fundo']}")
    if cor and cor["fonte"]:
        partes.append(f"color:#{cor['fonte']}")
    return ";".join(partes)


@login_required
@permission_required("frequencia.view_lancamento", raise_exception=True)
def grade(request, ano, mes, equipe_id=None):
    fechamento = get_object_or_404(FechamentoMes, ano=ano, mes=mes)
    equipes = list(Equipe.objects.filter(ativa=True))
    if not equipes:
        raise Http404("Nenhuma equipe cadastrada.")
    if equipe_id is None:
        return redirect("grade", ano=ano, mes=mes, equipe_id=equipes[0].id)
    equipe = get_object_or_404(Equipe, pk=equipe_id, ativa=True)

    n = dias_no_mes(ano, mes)
    inicio, fim = date(ano, mes, 1), date(ano, mes, n)
    funcionarios = _funcionarios_da_grade(equipe, ano, mes)
    codigos = list(CodigoLancamento.objects.all())
    validos = {c.codigo for c in codigos}
    cores = {c.codigo: {"fundo": c.cor_fundo, "fonte": c.cor_fonte} for c in codigos}

    existentes = {
        (l.funcionario_id, l.data.day): l
        for l in Lancamento.objects.filter(funcionario__in=funcionarios, data__range=(inicio, fim))
    }
    valores = {chave: l.codigo_id for chave, l in existentes.items()}
    pode_editar = request.user.has_perm("frequencia.change_lancamento") and fechamento.edicao_liberada

    if request.method == "POST":
        if not request.user.has_perm("frequencia.change_lancamento"):
            raise PermissionDenied
        if not fechamento.edicao_liberada:
            messages.error(request, "Este mês não está aberto: não é possível alterar lançamentos.")
            return redirect("grade", ano=ano, mes=mes, equipe_id=equipe.id)

        novos, erros = {}, []
        for f in funcionarios:
            for dia in range(1, n + 1):
                campo = f"cel-{f.id}-{dia}"
                if campo not in request.POST:
                    continue                      # campo ausente = não mexer
                codigo = request.POST[campo].strip().upper()
                if codigo and codigo not in validos:
                    erros.append(f"{f.nome}, dia {dia}: código inválido '{codigo}'")
                    continue
                novos[(f.id, dia)] = codigo
        if erros:
            valores.update({k: v for k, v in novos.items() if v in validos or v == ""})
            for erro in erros[:5]:
                messages.error(request, erro)
            messages.error(request, "Nada foi salvo. Corrija os códigos e salve de novo.")
        else:
            alteracoes = 0
            try:
                with transaction.atomic():
                    for (fid, dia), codigo in novos.items():
                        atual = existentes.get((fid, dia))
                        if codigo == "":
                            if atual:
                                atual.delete()
                                alteracoes += 1
                        elif atual is None:
                            Lancamento.objects.create(
                                funcionario_id=fid, data=date(ano, mes, dia), codigo_id=codigo)
                            alteracoes += 1
                        elif atual.codigo_id != codigo:
                            atual.codigo_id = codigo
                            atual.save()
                            alteracoes += 1
            except MesNaoAbertoErro as erro:       # o mês foi conferido/fechado enquanto você editava
                messages.error(request, f"Nada foi salvo. {erro}")
                return redirect("grade", ano=ano, mes=mes, equipe_id=equipe.id)
            messages.success(request, f"{alteracoes} alteração(ões) salva(s) na equipe {equipe.sigla}.")
            return redirect("grade", ano=ano, mes=mes, equipe_id=equipe.id)

    fins_de_semana = {d for d in range(1, n + 1) if date(ano, mes, d).weekday() >= 5}
    tabela = tabela_codigos()
    linhas = []
    for f in funcionarios:
        celulas, lanc = [], {}
        for d in range(1, n + 1):
            valor = valores.get((f.id, d), "")
            celulas.append({
                "dia": d, "valor": valor, "campo": f"cel-{f.id}-{d}",
                "fim_semana": d in fins_de_semana, "estilo": _estilo(cores.get(valor)),
            })
            if valor in validos:
                lanc[date(ano, mes, d)] = valor
        linhas.append({"funcionario": f, "celulas": celulas, "indices": calcular_indices(ano, mes, lanc, tabela)})

    cabecalho_dias = [
        {"dia": d, "sigla": SIGLAS_DIA[date(ano, mes, d).weekday()], "fim_semana": d in fins_de_semana}
        for d in range(1, n + 1)
    ]
    return render(request, "frequencia/grade.html", {
        "fechamento": fechamento, "nome_mes": f"{MESES[mes - 1].capitalize()} de {ano}",
        "equipes": equipes, "equipe": equipe, "linhas": linhas,
        "cabecalho_dias": cabecalho_dias, "codigos": codigos,
        "cores": {k: {"fundo": ("#" + v["fundo"]) if v["fundo"] else "",
                      "fonte": ("#" + v["fonte"]) if v["fonte"] else ""} for k, v in cores.items()},
        "pode_editar": pode_editar,
        "motivo_bloqueio": None if fechamento.edicao_liberada else
                           f"Mês {fechamento.get_status_display().lower()}: somente leitura.",
    })


@login_required
@permission_required("frequencia.view_lancamento", raise_exception=True)
@require_POST
def api_indices(request):
    """Calcula os índices de uma linha da grade (a regra fica só no Python)."""
    try:
        dados = json.loads(request.body)
        ano, mes, codigos = int(dados["ano"]), int(dados["mes"]), dados["codigos"]
        if not (1 <= mes <= 12 and 2000 <= ano <= 2100):
            raise ValueError("mês/ano fora do intervalo")
        if not isinstance(codigos, list) or len(codigos) != dias_no_mes(ano, mes):
            raise ValueError("quantidade de dias incorreta")
        lanc = {date(ano, mes, d): str(c).strip().upper()
                for d, c in enumerate(codigos, start=1) if c}
        ind = calcular_indices(ano, mes, lanc, tabela_codigos())
    except (ValueError, KeyError, TypeError, CodigoInvalido) as erro:
        return JsonResponse({"erro": str(erro)}, status=400)
    return JsonResponse({"da": ind.da, "aa": ind.aa, "ale": ind.ale, "gap": ind.gap, "ins": ind.ins})


# ---------------------------------------------------------------------------
# Download das planilhas
# ---------------------------------------------------------------------------
GERADORES = {
    ("frequencia", "xlsx"): (planilhas.gerar_frequencia_xlsx, "controle_frequencia",
                             "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ("frequencia", "csv"): (planilhas.gerar_frequencia_csv, "controle_frequencia",
                            "text/csv; charset=utf-8"),
    ("folga", "xlsx"): (planilhas.gerar_folga_xlsx, "direito_folga_mensal",
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ("folga", "csv"): (planilhas.gerar_folga_csv, "direito_folga_mensal",
                       "text/csv; charset=utf-8"),
}


@login_required
@permission_required("frequencia.gerar_planilhas", raise_exception=True)
@require_GET
def baixar_planilha(request, ano, mes, tipo, formato):
    """Gera na hora a planilha do mês (sempre a partir dos dados atuais do sistema)."""
    gerador = GERADORES.get((tipo, formato))
    if gerador is None:
        raise Http404("Planilha desconhecida.")
    fechamento = get_object_or_404(FechamentoMes, ano=ano, mes=mes)
    funcao, prefixo, tipo_mime = gerador
    resposta = HttpResponse(funcao(fechamento), content_type=tipo_mime)
    resposta["Content-Disposition"] = f'attachment; filename="{prefixo}_{ano}-{mes:02d}.{formato}"'
    resposta["Cache-Control"] = "no-store"   # dados de pessoal: nada de cópia em cache
    auditoria.registrar(request, auditoria.Acao.DOWNLOAD,
                        detalhe=f"{prefixo}_{ano}-{mes:02d}.{formato}")
    return resposta


# ---------------------------------------------------------------------------
# Fechamento do mês
# ---------------------------------------------------------------------------
PERMISSOES_ACAO = {
    "conferir": ("frequencia.conferir_fechamento",),
    "devolver": ("frequencia.conferir_fechamento", "frequencia.fechar_fechamento"),
    "fechar": ("frequencia.fechar_fechamento",),
    "reabrir": ("frequencia.reabrir_fechamento",),
}


def _acoes_disponiveis(user, fechamento):
    pode = lambda acao: any(user.has_perm(p) for p in PERMISSOES_ACAO[acao])
    status = fechamento.status
    acoes = []
    if status == FechamentoMes.Status.ABERTO and pode("conferir"):
        acoes.append("conferir")
    if status == FechamentoMes.Status.CONFERIDO:
        if pode("fechar"):
            acoes.append("fechar")
        if pode("devolver"):
            acoes.append("devolver")
    if status == FechamentoMes.Status.FECHADO and pode("reabrir"):
        acoes.append("reabrir")
    return acoes


@login_required
@permission_required("frequencia.view_fechamentomes", raise_exception=True)
def painel_fechamento(request, ano, mes):
    fechamento = get_object_or_404(FechamentoMes, ano=ano, mes=mes)
    return render(request, "frequencia/fechamento.html", {
        "fechamento": fechamento,
        "nome_mes": f"{MESES[mes - 1].capitalize()} de {ano}",
        "pendencias": fluxo.levantar_pendencias(fechamento),
        "eventos": fechamento.eventos.select_related("usuario"),
        "acoes": _acoes_disponiveis(request.user, fechamento),
        "min_justificativa": fluxo.MIN_JUSTIFICATIVA,
    })


@login_required
@require_POST
def acao_fechamento(request, ano, mes, acao):
    if acao not in PERMISSOES_ACAO:
        raise Http404("Ação desconhecida.")
    if not any(request.user.has_perm(p) for p in PERMISSOES_ACAO[acao]):
        raise PermissionDenied
    fechamento = get_object_or_404(FechamentoMes, ano=ano, mes=mes)
    justificativa = request.POST.get("justificativa", "")
    try:
        if acao == "conferir":
            fluxo.conferir(fechamento, request.user)
            messages.success(request, f"Mês {fechamento.referencia} conferido.")
        elif acao == "devolver":
            fluxo.devolver(fechamento, request.user, justificativa)
            messages.success(request, f"Mês {fechamento.referencia} devolvido para correção.")
        elif acao == "reabrir":
            fluxo.reabrir(fechamento, request.user, justificativa)
            messages.success(request, f"Mês {fechamento.referencia} reaberto.")
        else:
            resultado = fluxo.fechar(fechamento, request.user, confirmado=request.POST.get("confirmo") == "1")
            messages.success(
                request,
                f"Mês {fechamento.referencia} fechado. Saldos de folga gravados para "
                f"{resultado.saldos_gravados} funcionário(s).")
            for posterior, alterados in resultado.meses_recalculados:
                messages.warning(
                    request,
                    f"Saldos de {posterior.referencia} recalculados ({alterados} funcionário(s) com "
                    "saldo alterado). Gere de novo as planilhas de folga desse mês, se já foram emitidas.")
    except fluxo.FechamentoErro as erro:
        messages.error(request, str(erro))
    return redirect("fechamento", ano=ano, mes=mes)


# ---------------------------------------------------------------------------
# Importação de dados por CSV (funcionários e saldos de folga)
# ---------------------------------------------------------------------------
IMPORTACOES = {
    "funcionarios": {
        "titulo": "Importar funcionários",
        "perms": ("frequencia.add_funcionario", "frequencia.change_funcionario"),
        "colunas": importacao.COLUNAS_FUNCIONARIOS,
        "modelo": importacao.MODELO_FUNCIONARIOS,
        "ajuda": ("Cadastra funcionários novos e atualiza os que já existem (mesmo R.E). Quem não está no "
                  "arquivo não é alterado nem desativado. A equipe pode ser o nome ou a sigla."),
    },
    "saldos": {
        "titulo": "Importar saldos de folga",
        "perms": ("frequencia.add_saldofolga", "frequencia.change_saldofolga"),
        "colunas": importacao.COLUNAS_SALDOS,
        "modelo": importacao.MODELO_SALDOS,
        "ajuda": ("Informe o saldo no FIM do mês escolhido. Ao implantar o sistema, é o mês anterior ao primeiro "
                  "mês lançado (primeiro mês = janeiro/2026: use dezembro/2025). Contador = serviços de 12h "
                  "acumulados (0 a 13); pendentes = folgas já conquistadas e ainda não tiradas."),
    },
}


def _importacao_ou_404(request, tipo):
    config = IMPORTACOES.get(tipo)
    if config is None:
        raise Http404("Importação desconhecida.")
    if not all(request.user.has_perm(p) for p in config["perms"]):
        raise PermissionDenied
    return config


@login_required
def importar_inicio(request):
    disponiveis = [(tipo, c["titulo"], c["ajuda"]) for tipo, c in IMPORTACOES.items()
                   if all(request.user.has_perm(p) for p in c["perms"])]
    if not disponiveis:
        raise PermissionDenied
    return render(request, "frequencia/importar.html", {"tipo": None, "disponiveis": disponiveis})


@login_required
@require_GET
def importar_modelo(request, tipo):
    config = _importacao_ou_404(request, tipo)
    resposta = HttpResponse("\ufeff" + config["modelo"], content_type="text/csv; charset=utf-8")
    resposta["Content-Disposition"] = f'attachment; filename="modelo_{tipo}.csv"'
    resposta["Cache-Control"] = "no-store"
    return resposta


@login_required
def importar_dados(request, tipo):
    config = _importacao_ou_404(request, tipo)
    contexto = {"tipo": tipo, "config": config, "ano": request.POST.get("ano", ""),
                "mes": request.POST.get("mes", "")}
    if request.method != "POST":
        return render(request, "frequencia/importar.html", contexto)

    confirmando = request.POST.get("acao") == "gravar"
    try:
        if confirmando:
            texto = request.POST.get("conteudo", "")
            if len(texto.encode("utf-8")) > importacao.TAMANHO_MAXIMO:
                raise importacao.ImportacaoErro("Arquivo grande demais (máximo de 1 MB).")
        else:
            arquivo = request.FILES.get("arquivo")
            if arquivo is None:
                raise importacao.ImportacaoErro("Escolha o arquivo CSV.")
            texto = importacao.decodificar(arquivo.read(importacao.TAMANHO_MAXIMO + 1))
        if tipo == "funcionarios":
            resultado = importacao.importar_funcionarios(texto, gravar=confirmando)
        else:
            try:
                ano, mes = int(request.POST.get("ano", "")), int(request.POST.get("mes", ""))
            except ValueError:
                raise importacao.ImportacaoErro("Informe o ano e o mês do saldo.") from None
            resultado = importacao.importar_saldos(texto, ano, mes, gravar=confirmando)
    except importacao.ImportacaoErro as erro:
        messages.error(request, str(erro))
        return render(request, "frequencia/importar.html", contexto)

    if confirmando and resultado.gravado:
        detalhe = (f"{tipo}: {resultado.criados} novo(s), {resultado.atualizados} atualizado(s), "
                   f"{resultado.sem_mudanca} sem mudança")
        if tipo == "saldos":
            detalhe += f" ({mes:02d}/{ano})"
        auditoria.registrar(request, auditoria.Acao.IMPORTACAO, detalhe=detalhe)
        messages.success(request, f"Importação concluída: {resultado.criados} novo(s), "
                                  f"{resultado.atualizados} atualizado(s), {resultado.sem_mudanca} sem mudança.")
        return redirect("importar_inicio")
    contexto.update(resultado=resultado, conteudo=texto, colunas_tabela=list(resultado.linhas[0].dados)
                    if resultado.linhas else [])
    return render(request, "frequencia/importar.html", contexto)
