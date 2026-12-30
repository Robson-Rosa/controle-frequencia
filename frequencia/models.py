"""
Modelos do sistema de controle de frequência.

Regras de cadastro garantidas pelo banco:
  - R.E único por funcionário;
  - um único lançamento por funcionário em cada dia;
  - um único fechamento por mês/ano;
  - um único saldo de folga por funcionário em cada mês/ano.
"""
from datetime import date as _date

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from simple_history.models import HistoricalRecords


def normalizar_espacos(valor: str) -> str:
    """Remove espaços nas pontas e colapsa espaços repetidos."""
    return " ".join((valor or "").split())


def normalizar_re(valor: str) -> str:
    """R.E sempre como texto, sem espaços e com letras maiúsculas (ex.: 108445-A)."""
    return normalizar_espacos(valor).replace(" ", "").upper()


def normalizar_posto(valor: str) -> str:
    """Padroniza o símbolo do grau: '1° Sgt PM ' -> '1º Sgt PM'."""
    return normalizar_espacos(valor).replace("°", "º")


class Equipe(models.Model):
    nome = models.CharField("nome completo", max_length=40, unique=True)
    sigla = models.CharField("sigla impressa na planilha", max_length=20)
    regime_12h = models.BooleanField(
        "regime de 12h (entra na planilha de direito a folga)", default=False
    )
    ordem = models.PositiveSmallIntegerField("ordem na planilha", default=0)
    ativa = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem", "nome"]
        verbose_name = "equipe"
        verbose_name_plural = "equipes"

    def __str__(self):
        return self.nome


class Funcionario(models.Model):
    re = models.CharField("R.E", max_length=15, unique=True)
    posto_graduacao = models.CharField("posto/graduação", max_length=30)
    nome = models.CharField("nome", max_length=60)
    equipe = models.ForeignKey(
        Equipe, on_delete=models.PROTECT, related_name="funcionarios"
    )
    ordem = models.PositiveIntegerField(
        "ordem (antiguidade)", default=0,
        help_text="Posição do funcionário dentro da equipe na planilha.",
    )
    ativo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["equipe__ordem", "ordem", "nome"]
        verbose_name = "funcionário"
        verbose_name_plural = "funcionários"

    def save(self, *args, **kwargs):
        self.re = normalizar_re(self.re)
        self.posto_graduacao = normalizar_posto(self.posto_graduacao)
        self.nome = normalizar_espacos(self.nome).upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.re} - {self.posto_graduacao} {self.nome}"


class CodigoLancamento(models.Model):
    class Efeito(models.TextChoices):
        SOMA = "SOMA", "Soma no contador de serviços de 12h"
        NENHUM = "NENHUM", "Não altera o contador"
        PAUSA = "PAUSA", "Interrompe sem zerar o contador"
        ZERA = "ZERA", "Interrompe e zera o contador"

    codigo = models.CharField("código", max_length=3, primary_key=True)
    descricao = models.CharField("descrição", max_length=80)
    valor_servico = models.PositiveSmallIntegerField(
        "valor numérico", null=True, blank=True,
        help_text="Usado em D.A e A.A (0, 1 ou 2). Vazio para códigos não numéricos.",
    )
    efeito_contador = models.CharField(
        "efeito na contagem de folga", max_length=6, choices=Efeito.choices
    )
    cor_fundo = models.CharField("cor de fundo (hex)", max_length=6, blank=True)
    cor_fonte = models.CharField("cor da fonte (hex)", max_length=6, blank=True)
    ordem = models.PositiveSmallIntegerField("ordem na lista", default=0)

    class Meta:
        ordering = ["ordem", "codigo"]
        verbose_name = "código de lançamento"
        verbose_name_plural = "códigos de lançamento"

    def save(self, *args, **kwargs):
        self.codigo = (self.codigo or "").strip().upper()
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        self.codigo = (self.codigo or "").strip().upper()
        if self.valor_servico is not None and self.valor_servico > 24:
            raise ValidationError({"valor_servico": "Informe um valor numérico entre 0 e 24."})

    def __str__(self):
        return f"{self.codigo} - {self.descricao}"


class MesNaoAbertoErro(Exception):
    """Tentativa de alterar um lançamento de um mês que não está aberto."""


class Lancamento(models.Model):
    funcionario = models.ForeignKey(
        Funcionario, on_delete=models.PROTECT, related_name="lancamentos"
    )
    data = models.DateField(db_index=True)
    codigo = models.ForeignKey(
        CodigoLancamento, on_delete=models.PROTECT, related_name="lancamentos"
    )
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["data", "funcionario"]
        verbose_name = "lançamento"
        verbose_name_plural = "lançamentos"
        constraints = [
            models.UniqueConstraint(
                fields=["funcionario", "data"], name="lancamento_unico_por_dia"
            )
        ]

    def _exigir_mes_aberto(self):
        """Trava definitiva: mês conferido ou fechado não aceita criar, alterar nem apagar."""
        data = self.data
        if isinstance(data, str):
            data = _date.fromisoformat(data)
        fechamento = FechamentoMes.objects.filter(ano=data.year, mes=data.month).first()
        if fechamento is not None and not fechamento.edicao_liberada:
            raise MesNaoAbertoErro(
                f"O mês {fechamento.referencia} está {fechamento.get_status_display().lower()}: "
                "os lançamentos não podem ser alterados."
            )

    def clean(self):
        super().clean()
        if self.data:
            try:
                self._exigir_mes_aberto()
            except MesNaoAbertoErro as erro:
                raise ValidationError(str(erro))

    def save(self, *args, **kwargs):
        self._exigir_mes_aberto()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        self._exigir_mes_aberto()
        return super().delete(*args, **kwargs)

    def __str__(self):
        return f"{self.funcionario.nome} {self.data:%d/%m/%Y}: {self.codigo_id}"


class FechamentoMes(models.Model):
    class Status(models.TextChoices):
        ABERTO = "ABERTO", "Aberto"
        CONFERIDO = "CONFERIDO", "Conferido"
        FECHADO = "FECHADO", "Fechado"

    ano = models.PositiveSmallIntegerField()
    mes = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(12)]
    )
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.ABERTO
    )
    # Cabeçalho da planilha: muda a cada mês
    opm = models.CharField("OPM", max_length=80, blank=True)
    cod_opm = models.CharField("código da OPM", max_length=20, blank=True)
    local = models.CharField("local (rodapé)", max_length=80, blank=True)
    # Assinaturas: escolhidas a cada mês
    elaborador_nome = models.CharField(max_length=80, blank=True)
    elaborador_funcao = models.CharField(max_length=80, blank=True)
    conferente_nome = models.CharField(max_length=80, blank=True)
    conferente_funcao = models.CharField(max_length=80, blank=True)
    comandante_nome = models.CharField(max_length=80, blank=True)
    comandante_funcao = models.CharField(max_length=80, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["-ano", "-mes"]
        verbose_name = "fechamento mensal"
        verbose_name_plural = "fechamentos mensais"
        constraints = [
            models.UniqueConstraint(
                fields=["ano", "mes"], name="fechamento_unico_por_mes"
            )
        ]
        permissions = [
            ("conferir_fechamento", "Pode conferir o mês"),
            ("fechar_fechamento", "Pode fechar o mês"),
            ("reabrir_fechamento", "Pode reabrir um mês fechado"),
            ("gerar_planilhas", "Pode gerar as planilhas do mês"),
        ]

    @property
    def referencia(self) -> str:
        return f"{self.mes:02d}/{self.ano}"

    @property
    def edicao_liberada(self) -> bool:
        """Só um mês ABERTO aceita lançamentos e alteração do cabeçalho."""
        return self.status == self.Status.ABERTO

    def __str__(self):
        return f"{self.referencia} ({self.get_status_display()})"


class SaldoFolga(models.Model):
    """Estado da contagem de folga de um funcionário ao FIM de um mês.

    O estado final de um mês é o estado inicial do mês seguinte.
    """
    funcionario = models.ForeignKey(
        Funcionario, on_delete=models.PROTECT, related_name="saldos_folga"
    )
    ano = models.PositiveSmallIntegerField()
    mes = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(12)]
    )
    contador_final = models.PositiveSmallIntegerField(
        "serviços de 12h acumulados", default=0,
        validators=[MaxValueValidator(13)],
    )
    pendentes_finais = models.PositiveSmallIntegerField(
        "direitos de folga pendentes", default=0
    )

    class Meta:
        ordering = ["-ano", "-mes", "funcionario"]
        verbose_name = "saldo de folga"
        verbose_name_plural = "saldos de folga"
        constraints = [
            models.UniqueConstraint(
                fields=["funcionario", "ano", "mes"], name="saldo_unico_por_mes"
            )
        ]

    def __str__(self):
        return f"{self.funcionario.nome} {self.mes:02d}/{self.ano}"


class EventoFechamento(models.Model):
    """Registro imutável de cada passo do fluxo de fechamento (quem, quando e por quê)."""

    class Acao(models.TextChoices):
        CONFERIR = "CONFERIR", "Conferido"
        DEVOLVER = "DEVOLVER", "Devolvido para correção"
        FECHAR = "FECHAR", "Fechado"
        REABRIR = "REABRIR", "Reaberto"
        RECALCULAR = "RECALCULAR", "Saldos recalculados"

    fechamento = models.ForeignKey(
        FechamentoMes, on_delete=models.PROTECT, related_name="eventos"
    )
    acao = models.CharField(max_length=10, choices=Acao.choices)
    status_anterior = models.CharField(max_length=10, choices=FechamentoMes.Status.choices)
    status_novo = models.CharField(max_length=10, choices=FechamentoMes.Status.choices)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    em = models.DateTimeField(auto_now_add=True)
    justificativa = models.TextField(blank=True)

    class Meta:
        ordering = ["em", "id"]
        verbose_name = "evento de fechamento"
        verbose_name_plural = "eventos de fechamento"

    def __str__(self):
        return f"{self.fechamento.referencia} {self.get_acao_display()} por {self.usuario}"


class RegistroAuditoria(models.Model):
    """Trilha de acessos: logins, falhas, saídas e downloads de planilhas (nunca é apagada pelo sistema)."""

    class Acao(models.TextChoices):
        LOGIN = "LOGIN", "Entrada no sistema"
        LOGIN_FALHA = "LOGIN_FALHA", "Tentativa de login incorreta"
        LOGOUT = "LOGOUT", "Saída do sistema"
        DOWNLOAD = "DOWNLOAD", "Download de planilha"
        IMPORTACAO = "IMPORTACAO", "Importação de dados"

    em = models.DateTimeField(auto_now_add=True, db_index=True)
    acao = models.CharField(max_length=12, choices=Acao.choices, db_index=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    nome_usuario = models.CharField("usuário informado", max_length=150, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    detalhe = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-em", "-id"]
        verbose_name = "registro de auditoria"
        verbose_name_plural = "registros de auditoria"

    def __str__(self):
        return f"{self.em:%d/%m/%Y %H:%M} {self.get_acao_display()} {self.nome_usuario}"
