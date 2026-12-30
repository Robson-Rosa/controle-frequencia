# Regras de negócio

## Códigos de lançamento

| Código | Significado | Valor no D.A | Efeito na contagem de folga |
| --- | --- | --- | --- |
| 0 | Serviço inferior a 8h | 0 | Nenhum: não conta e não interrompe |
| 1 | Serviço de 8h | 1 | Nenhum: não conta e não interrompe |
| 2 | Serviço de 12h | 2 | Soma 1 serviço |
| A | Folga | | Pausa, sem zerar |
| AM | Folga mensal | | Pausa e consome um direito acumulado |
| DS | Dispensa de serviço | | Pausa, sem zerar |
| DR | Dispensa recompensa | | Pausa, sem zerar |
| F | Férias | | Zera |
| LPA | Licença paternidade | | Zera |
| LTS | Licença para tratamento de saúde | | Zera |
| CV | Convalescência | | Zera |
| AUS | Ausente (transferido, adido, demitido, aposentado) | | Zera |

Os efeitos ficam em tabela de dados (`CodigoLancamento`). O administrador pode criar códigos novos escolhendo o efeito (soma, nenhum, pausa ou zera).

## Índices mensais

| Índice | Cálculo |
| --- | --- |
| D.A | Soma dos valores dos serviços do mês |
| A.A | Quantidade de dias com serviço lançado (cada código numérico conta 1, inclusive o 0) |
| GAP e INS | Dias do mês menos os dias com AUS |
| ALE | GAP menos os dias com CV |

Férias (F) e LTS não reduzem nenhum índice.

## Direito à folga mensal

- Vale apenas para equipes em regime de 12h.
- Cada serviço de 12h (código 2) soma 1 ao contador.
- Ao chegar a **14**, nasce **1 folga mensal**, válida a partir do **dia seguinte** ao 14.º serviço. O contador volta a 0 e o próximo serviço de 12h conta como 1.
- Folgas não usadas se acumulam entre meses.
- O código AM consome uma folga acumulada. Lançar AM sem direito gera um aviso no fechamento.
- Códigos com efeito "pausa" mantêm o contador. Códigos com efeito "zera" voltam o contador a 0.

## Fechamento do mês

1. **Aberto**: o Elaborador lança a frequência.
2. **Conferido**: o Conferente aprova, e o mês fica travado.
3. **Fechado**: o Comandante fecha, e os saldos de folga são gravados.

Regras adicionais:

- Só se fecha um mês se o anterior estiver fechado.
- Devolução e reabertura exigem justificativa de pelo menos 10 caracteres.
- Se houver pontos de atenção (células em branco, AM sem direito, sem saldo anterior), o fechamento pede confirmação.
- Reabrir e fechar de novo recalcula os saldos dos meses seguintes.

## Referência de testes

`frequencia/tests/dados/jan2026_referencia.json` guarda um mês completo de 23 funcionários fictícios com os resultados esperados de cada índice. O teste `test_referencia_jan2026.py` confronta o motor e a apuração pelo banco com essa referência.
