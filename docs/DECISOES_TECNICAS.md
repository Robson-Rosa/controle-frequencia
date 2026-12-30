# Decisões técnicas

Cada decisão segue o formato: contexto, escolha e consequência.

## 1. Motor de regras puro e separado do banco

- **Contexto**: o direito à folga é a parte mais sensível do sistema; um erro altera o direito de alguém.
- **Escolha**: `regras.py` recebe listas e devolve resultados, sem importar models.
- **Consequência**: testes rápidos e fáceis de ler; a regra pode mudar sem mexer em telas.

## 2. Efeito dos códigos em dados, não em código

- **Contexto**: a organização precisa criar códigos novos sem pedir mudança no programa.
- **Escolha**: o motor recebe uma tabela `{código: (valor, efeito)}` montada a partir de `CodigoLancamento`.
- **Consequência**: novos códigos funcionam na grade, nas planilhas e na legenda. Os códigos do sistema são protegidos contra exclusão.

## 3. Índices gravados como valores nas planilhas

- **Contexto**: planilhas com fórmulas aparecem vazias em visualizadores que não recalculam.
- **Escolha**: D.A, A.A, ALE, GAP e INS são gravados como números calculados pelo sistema.
- **Consequência**: qualquer visualizador mostra os valores; a fonte de verdade é o sistema, não a planilha.

## 4. 2FA TOTP, sem SMS nem e-mail

- **Contexto**: rede interna, sem garantia de e-mail e com custo zero.
- **Escolha**: aplicativo autenticador (TOTP) obrigatório para Elaborador, Conferente e Administrador.
- **Consequência**: funciona offline; depende de o relógio do servidor e do celular estarem certos.

## 5. Bloqueio por tentativas com django-axes

- **Escolha**: 5 erros bloqueiam por 30 minutos. A tela informa as tentativas restantes.
- **Consequência**: reduz força bruta. O Administrador pode liberar um usuário.

## 6. Fechamento por etapas, com travamento no modelo

- **Contexto**: o mês precisa de revisão por pessoas diferentes, e o histórico não pode ser mudado depois.
- **Escolha**: máquina de estados em `fechamento.py` e verificação no `save()` de `Lancamento`.
- **Consequência**: nem o painel administrativo consegue alterar lançamentos de mês fechado.

## 7. Backups criptografados e verificados

- **Escolha**: `pg_dump` em formato custom, criptografia Fernet, retenção de 60 dias e teste semanal de restauração em banco temporário.
- **Consequência**: um backup que não restaura é detectado cedo. A chave deve ficar fora do servidor.

## 8. Senha do banco por arquivo temporário (`pgpass`)

- **Contexto**: a variável `PGPASSWORD` falhou com senhas com acentos e símbolos no Windows.
- **Escolha**: arquivo `pgpass` temporário, com escape de `\` e `:`, removido ao final.
- **Consequência**: funciona com qualquer senha e não deixa a senha no ambiente do processo.

## 9. Caddy na frente do Waitress

- **Escolha**: Caddy cuida do HTTPS (`tls internal`); o Waitress só escuta em `127.0.0.1`.
- **Consequência**: certificados sem custo e sem expor o servidor de aplicação à rede.

## 10. Dados de teste sempre fictícios

- **Escolha**: nenhum dado real no repositório; o CSV real de funcionários nunca é versionado.
- **Consequência**: o repositório pode ser público sem risco para as pessoas.
