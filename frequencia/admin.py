from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import (
    CodigoLancamento,
    Equipe,
    EventoFechamento,
    FechamentoMes,
    Funcionario,
    Lancamento,
    MesNaoAbertoErro,
    RegistroAuditoria,
    SaldoFolga,
)
from .regras import TABELA_PADRAO

admin.site.site_header = "Controle de Frequência"
admin.site.site_title = "Controle de Frequência"
admin.site.index_title = "Administração"


@admin.register(Equipe)
class EquipeAdmin(admin.ModelAdmin):
    list_display = ("nome", "sigla", "regime_12h", "ordem", "ativa")
    list_editable = ("ordem",)
    list_filter = ("regime_12h", "ativa")


@admin.register(Funcionario)
class FuncionarioAdmin(SimpleHistoryAdmin):
    list_display = ("re", "posto_graduacao", "nome", "equipe", "ordem", "ativo")
    list_filter = ("equipe", "ativo")
    search_fields = ("re", "nome")
    ordering = ("equipe__ordem", "ordem")


@admin.register(CodigoLancamento)
class CodigoLancamentoAdmin(admin.ModelAdmin):
    list_display = ("codigo", "descricao", "valor_servico", "efeito_contador", "ordem")
    list_editable = ("ordem",)

    # Os códigos do sistema (0, 1, 2, A, AM, F, LPA, DS, LTS, CV, DR, AUS) têm regras próprias
    # no cálculo: não podem ser apagados nem ter código, valor ou efeito alterados.
    # Os criados pelo administrador seguem o "valor numérico" e o "efeito na contagem" escolhidos.
    def get_readonly_fields(self, request, obj=None):
        if obj is not None and obj.codigo in TABELA_PADRAO:
            return ("codigo", "valor_servico", "efeito_contador")
        return ()

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.codigo in TABELA_PADRAO:
            return False
        return super().has_delete_permission(request, obj)

    def get_actions(self, request, *args, **kwargs):
        acoes = super().get_actions(request, *args, **kwargs)
        acoes.pop("delete_selected", None)     # exclusão só pela página de cada código (com a trava)
        return acoes


def _mes_travado(lancamento) -> bool:
    if lancamento is None:
        return False
    try:
        lancamento._exigir_mes_aberto()
    except MesNaoAbertoErro:
        return True
    return False


@admin.register(Lancamento)
class LancamentoAdmin(SimpleHistoryAdmin):
    list_display = ("funcionario", "data", "codigo")
    list_filter = ("codigo", "funcionario__equipe")
    search_fields = ("funcionario__re", "funcionario__nome")
    date_hierarchy = "data"
    autocomplete_fields = ("funcionario",)

    # Mês conferido ou fechado: somente leitura, também aqui no painel administrativo.
    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and not _mes_travado(obj)

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and not _mes_travado(obj)

    def get_actions(self, request, *args, **kwargs):
        acoes = super().get_actions(request, *args, **kwargs)
        acoes.pop("delete_selected", None)      # a exclusão em massa ignoraria a trava do mês
        return acoes


@admin.register(FechamentoMes)
class FechamentoMesAdmin(SimpleHistoryAdmin):
    list_display = ("referencia", "status", "opm", "local")
    list_filter = ("status", "ano")
    # A situação do mês só muda pelo fluxo conferir/fechar/reabrir (com registro e justificativa).
    readonly_fields = ("status",)


@admin.register(EventoFechamento)
class EventoFechamentoAdmin(admin.ModelAdmin):
    """Registro de auditoria: somente consulta."""
    list_display = ("fechamento", "acao", "status_anterior", "status_novo", "usuario", "em")
    list_filter = ("acao", "fechamento__ano")
    search_fields = ("usuario__username", "justificativa")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SaldoFolga)
class SaldoFolgaAdmin(admin.ModelAdmin):
    list_display = ("funcionario", "mes", "ano", "contador_final", "pendentes_finais")
    list_filter = ("ano", "mes", "funcionario__equipe")
    search_fields = ("funcionario__re", "funcionario__nome")


@admin.register(RegistroAuditoria)
class RegistroAuditoriaAdmin(admin.ModelAdmin):
    """Trilha de acessos: somente consulta."""
    list_display = ("em", "acao", "nome_usuario", "ip", "detalhe")
    list_filter = ("acao",)
    search_fields = ("nome_usuario", "ip", "detalhe")
    date_hierarchy = "em"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_actions(self, request, *args, **kwargs):
        return {}
