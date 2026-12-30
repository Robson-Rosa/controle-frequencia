MESES = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]
SIGLAS_DIA = ["SEG", "TER", "QUA", "QUI", "SEX", "SÁB", "DOM"]
MESES_ABREV = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
DIAS_SEMANA_EXTENSO = [
    "segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
    "sexta-feira", "sábado", "domingo",
]


def data_por_extenso(data) -> str:
    """21 de dezembro de 2026"""
    return f"{data.day} de {MESES[data.month - 1]} de {data.year}"


def linha_local_data(local: str, data) -> str:
    """Quartel em Cotia, segunda-feira, 21 de dezembro de 2026"""
    texto = f"{DIAS_SEMANA_EXTENSO[data.weekday()]}, {data_por_extenso(data)}"
    return f"{local.strip()}, {texto}" if local and local.strip() else texto
