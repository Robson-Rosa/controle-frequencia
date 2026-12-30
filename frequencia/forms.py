from django import forms

from .models import FechamentoMes
from .utils import MESES

CAMPOS_CABECALHO = [
    "opm", "cod_opm", "local",
    "elaborador_nome", "elaborador_funcao",
    "conferente_nome", "conferente_funcao",
    "comandante_nome", "comandante_funcao",
]

ROTULOS = {
    "opm": "OPM",
    "cod_opm": "Código da OPM",
    "local": "Local (rodapé)",
    "elaborador_nome": "Elaborador: nome",
    "elaborador_funcao": "Elaborador: posto e função",
    "conferente_nome": "Conferente: nome",
    "conferente_funcao": "Conferente: posto e função",
    "comandante_nome": "Comandante: nome",
    "comandante_funcao": "Comandante: posto e função",
}


class CabecalhoForm(forms.ModelForm):
    """Cabeçalho e assinaturas: escolhidos a cada mês."""

    class Meta:
        model = FechamentoMes
        fields = CAMPOS_CABECALHO
        labels = ROTULOS


class NovoMesForm(forms.ModelForm):
    mes = forms.TypedChoiceField(
        label="Mês", coerce=int,
        choices=[(i, nome.capitalize()) for i, nome in enumerate(MESES, start=1)],
    )

    class Meta:
        model = FechamentoMes
        fields = ["ano", "mes"] + CAMPOS_CABECALHO
        labels = {**ROTULOS, "ano": "Ano"}

    def clean_ano(self):
        ano = self.cleaned_data["ano"]
        if not 2000 <= ano <= 2100:
            raise forms.ValidationError("Informe um ano entre 2000 e 2100.")
        return ano
