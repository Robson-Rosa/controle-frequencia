# Como contribuir

Obrigado pelo interesse. Este guia explica como preparar o ambiente e enviar uma mudança.

## Preparar o ambiente

```bash
git clone https://github.com/Robson-Rosa/controle-frequencia.git
cd controle-frequencia
python -m venv .venv
source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt ruff
```

Crie o `.env` de desenvolvimento descrito no [README](README.md).

## Fluxo de trabalho

1. Crie uma branch a partir de `main`: `git checkout -b feature/nome-curto`.
2. Faça mudanças pequenas e focadas.
3. Rode `ruff check .` e `pytest`. Os dois devem passar.
4. Escreva ou ajuste testes para o que mudou. Mudanças em `regras.py` sempre precisam de teste.
5. Faça commits com mensagens claras no imperativo, por exemplo: `Corrige contagem de folga após férias`.
6. Abra um Pull Request preenchendo o modelo.

## Regras do projeto

- Regra de negócio fica em `frequencia/regras.py`, sem acesso a banco.
- Telas finas: a lógica fica em módulos de serviço.
- Dados de exemplo são sempre fictícios.
- Mudança de modelo exige migração: `python manage.py makemigrations frequencia`.
