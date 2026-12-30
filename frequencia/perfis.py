"""Perfis de acesso (grupos) e suas permissões."""

VER_TUDO = [
    "view_equipe", "view_funcionario", "view_codigolancamento",
    "view_lancamento", "view_fechamentomes", "view_saldofolga",
]

PERFIS = {
    # Lança a frequência e preenche o cabeçalho/assinaturas do mês.
    "Elaborador": VER_TUDO + [
        "add_lancamento", "change_lancamento", "delete_lancamento",
        "add_fechamentomes", "change_fechamentomes",
        "gerar_planilhas",
    ],
    # Confere o que foi lançado. Não altera lançamentos.
    "Conferente": VER_TUDO + [
        "conferir_fechamento", "gerar_planilhas",
    ],
    # Fecha e reabre o mês. Não altera lançamentos.
    "Comandante": VER_TUDO + [
        "fechar_fechamento", "reabrir_fechamento", "gerar_planilhas",
    ],
    # Cadastros e usuários. Não altera lançamentos.
    "Administrador": VER_TUDO + [
        "add_equipe", "change_equipe",
        "add_funcionario", "change_funcionario",
        "add_saldofolga", "change_saldofolga",
        "add_codigolancamento", "change_codigolancamento",
        "view_historicalfuncionario", "view_historicallancamento",
        "view_historicalfechamentomes", "view_eventofechamento", "view_registroauditoria",
        "add_user", "change_user", "view_user", "view_group",
    ],
}

# Texto mostrado no painel inicial: "o que o seu perfil permite".
DESCRICOES = [
    ("frequencia.add_lancamento", "Lançar e corrigir a frequência"),
    ("frequencia.change_fechamentomes", "Preencher o cabeçalho e as assinaturas do mês"),
    ("frequencia.conferir_fechamento", "Conferir o mês"),
    ("frequencia.fechar_fechamento", "Fechar o mês"),
    ("frequencia.reabrir_fechamento", "Reabrir um mês fechado"),
    ("frequencia.gerar_planilhas", "Gerar as planilhas do mês"),
    ("frequencia.change_funcionario", "Cadastrar e editar funcionários e equipes"),
    ("frequencia.add_saldofolga", "Importar funcionários e saldos de folga por CSV"),
    ("auth.add_user", "Gerenciar usuários"),
]
