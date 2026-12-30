from django.urls import path

from . import views

urlpatterns = [
    path("", views.lista_meses, name="meses"),
    path("novo/", views.criar_mes, name="novo_mes"),
    path("importar/", views.importar_inicio, name="importar_inicio"),
    path("importar/<slug:tipo>/modelo.csv", views.importar_modelo, name="importar_modelo"),
    path("importar/<slug:tipo>/", views.importar_dados, name="importar_dados"),
    path("api/indices/", views.api_indices, name="api_indices"),
    path("<int:ano>/<int:mes>/cabecalho/", views.editar_cabecalho, name="cabecalho"),
    path("<int:ano>/<int:mes>/fechamento/", views.painel_fechamento, name="fechamento"),
    path("<int:ano>/<int:mes>/fechamento/<slug:acao>/", views.acao_fechamento, name="acao_fechamento"),
    path("<int:ano>/<int:mes>/planilha/<slug:tipo>.<slug:formato>", views.baixar_planilha,
         name="baixar_planilha"),
    path("<int:ano>/<int:mes>/", views.grade, name="grade"),
    path("<int:ano>/<int:mes>/<int:equipe_id>/", views.grade, name="grade"),
]
