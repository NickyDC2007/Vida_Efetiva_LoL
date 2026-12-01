# Vida Efetivada: vida efetiva ótima no League of Legends

Sistema full stack que recomenda como dividir um orçamento de ouro entre **Vida (HP)** e **Armadura**
para maximizar a **vida efetiva** de um campeão, considerando a composição de dano do time inimigo.
O ótimo é encontrado com derivadas (SymPy), classificado pelos testes da 1ª e 2ª derivada e explicado
passo a passo na tela, na seção **"Como a solução foi escolhida"**.

> **Analogia:** a vida é o tamanho do tanque de gasolina; a armadura é a economia do motor.
> Os dois se multiplicam, por isso o melhor costuma ser equilibrar.

## Persona

**Girrotinho** joga de tanque na rota do topo no ranqueado. Compra itens defensivos "no automático" e morre
nas lutas em equipe. Com o sistema, informa o campeão, o nível, o ouro disponível e o tipo de dano do
time inimigo e recebe, em segundos, quanto ouro colocar em Vida e quanto em Armadura, com a justificativa.

## Modelo matemático (resumo)

- **Variável de decisão:** `x` = ouro gasto em Vida, com `x ∈ [0, G]`; o resto, `G − x`, vai para Armadura.
- `H(x) = H₀ + x/c_H` e `A(x) = A₀ + (G − x)/c_A`, com `c_H = 400/150` e `c_A = 300/15` (patch 16.23.1).
- **Função objetivo** (vida efetiva mista, LoL Wiki):
  `f(x) = H(x) / [ p_f/(1 + A(x)/100) + p_m/(1 + MR/100) + p_v ]`
- Com só dano físico (`p_f = 1`): `f(x) = H(x)·(1 + A(x)/100)`, `f''(x) = −2/(100·c_H·c_A) < 0` (côncava) e
  `x* = [G + c_A(100 + A₀) − c_H·H₀] / 2`.
- **Método:** pontos críticos de `f'(x) = 0` em `(0, G)` (o numerador de `f'` tem grau ≤ 2) + bordas `0` e `G`;
  o maior `f` vence (Teorema de Weierstrass). A classificação usa os testes da 1ª e 2ª derivada.

A dedução completa está em [`notebooks/01_modelo_sympy.ipynb`](notebooks/01_modelo_sympy.ipynb).

## Requisitos

- Python 3.12+
- Navegador moderno. As fórmulas (KaTeX) e as fontes (Google Fonts) vêm de CDN; sem internet, as fórmulas
  aparecem como texto LaTeX e as fontes caem para as do sistema, mas o sistema continua funcionando.

## Instalação

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## Executar

```powershell
.venv\Scripts\python -m uvicorn backend.app.main:app --reload
```

- Sistema: http://127.0.0.1:8000
- Documentação interativa da API (Swagger): http://127.0.0.1:8000/docs

## Exemplos de uso

**Pela tela**, escolha um dos 4 modos no topo (a recomendação é recalculada enquanto você mexe nos controles):

| Modo | Pergunta que responde | O que aparece |
|---|---|---|
| **Ouro geral** | "Tenho X de ouro: como gastar em defesa?" | divisão ótima Vida × Armadura (derivadas) e a **melhor build com itens reais** da loja |
| **Contra o time inimigo** | "Que defesa fazer contra esses 5?" | o tipo de dano é estimado a partir dos 5 inimigos escolhidos pelas fotos |
| **Comparar itens** | "Qual item rende mais para mim agora?" | ranking de vida efetiva ganha a cada 1.000 de ouro, com ícones, e o aproveitamento em relação ao ótimo do modelo |
| **Modo livre** | experimentos do relatório | vida, armadura e RM digitadas à mão |

O orçamento vai de 0 a **30.000** de ouro. Passando o mouse sobre qualquer item (grade, build ou ranking),
aparece a **descrição completa** do item, como na loja do jogo (texto do Data Dragon convertido em HTML seguro
no servidor: cada tag da Riot vira um `<span>` sem atributos e todo o texto é escapado).

O botão **"Como a solução foi escolhida"**, no canto superior direito, abre um painel com a justificativa matemática
passo a passo do modo atual (ponto crítico, candidatos, testes da 1ª e 2ª derivada).

**Melhor build com itens reais (versão discreta do problema).** Os itens vêm em pacotes, então a busca escolhe
uma combinação com custo ≤ G e até 6 itens que maximize a vida efetiva, respeitando as regras da loja
(componentes podem repetir até 3 vezes, itens completos não repetem, um par de botas, itens iniciais ficam de fora).
Itens "dominados" (outro item custa no máximo o mesmo e dá pelo menos os mesmos atributos) são descartados antes
da busca; um teste compara o resultado com uma força bruta sem esse corte.

**Dano do time inimigo (hipótese).** Para cada campeão: físico = ataque/(ataque+magia) e mágico = magia/(ataque+magia),
com as notas de 0 a 10 do Data Dragon; alguns campeões têm uma fração fixa de dano verdadeiro
(tabela `DANO_VERDADEIRO` em `backend/app/dados.py`). O time é a média dos 5.

**Pela API** (PowerShell):

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/optimize -ContentType "application/json" -Body '{"campeao": "Malphite", "nivel": 11, "G": 3000, "p_f": 0.8, "p_m": 0.15, "p_v": 0.05}'
```

Resposta (trecho):

```json
{
  "resultado": {
    "x_otimo": 2188.9, "ouro_armadura": 811.1, "f_otimo": 4703.7,
    "d2f_otimo": -0.000328, "tipo": "interior",
    "classificacao": "Máximo global no interior do intervalo. f''(x*) < 0 → máximo local ..."
  },
  "curva": {"x": [...], "f": [...], "df": [...]},
  "sensibilidade": [{"p_f": 0.0, "x_otimo": 3000.0, "f_otimo": ...}, ...]
}
```

Também é possível informar os status direto (modo manual): `{"H0": 1500, "A0": 100, "MR": 50, "G": 1000}`.

### Endpoints

| Método | Rota | O que faz |
|---|---|---|
| GET | `/api/health` | status do servidor e patch dos dados |
| GET | `/api/champions` | lista de campeões |
| GET | `/api/champions/{id}?nivel=n` | vida, armadura e RM do campeão no nível `n` |
| GET | `/api/items` | itens com Vida/Armadura/RM do patch |
| GET | `/api/gold-values` | `c_H`, `c_A`, `c_MR` do patch |
| POST | `/api/optimize` | calcula o ótimo, a curva, a sensibilidade e a justificativa |
| GET | `/api/team-damage?ids=Darius,Ahri,...` | estima p_f, p_m, p_v de 1 a 5 campeões inimigos |
| POST | `/api/compare-items` | ganho de vida efetiva de cada item (campo `itens`: lista de ids) |
| POST | `/api/best-build` | as 3 melhores combinações de itens reais que cabem em G |
| GET | `/dd/champion/{id}.png`, `/dd/item/{id}.png` | fotos e ícones do snapshot local |
| GET / POST | `/api/scenarios` | lista / salva um cenário |
| GET / DELETE | `/api/scenarios/{id}` | obtém / exclui um cenário |
| GET | `/api/scenarios/export?formato=json\|csv` | exporta todos os cenários |
| POST | `/api/scenarios/import` | importa um arquivo `.json` ou `.csv` (campo `arquivo`) |

Erros sempre voltam como `{"erro": "mensagem clara em português"}`
(ex.: `422` para orçamento negativo ou frações que não somam 1; `404` para campeão inexistente).

## Reproduzir os experimentos com SymPy

```powershell
.venv\Scripts\python -m jupyter notebook notebooks/01_modelo_sympy.ipynb
```

O notebook deriva o modelo do zero (f, f', f'', ponto crítico, bordas, dano misto, limiar de sensibilidade)
e grava as figuras do relatório em `docs/figuras/`. Use *Kernel → Restart & Run All*.

## Testes

```powershell
.venv\Scripts\python -m pytest -q
```

- `backend/tests/test_modelo.py`: SymPy × fórmula fechada × **força bruta** (f avaliada a cada 1 de ouro)
  em 300 cenários aleatórios, casos de borda e validação das entradas.
- `backend/tests/test_api.py`: endpoints, mensagens de erro, salvar/excluir e exportar/importar (JSON e CSV).
- `backend/tests/test_itens.py`: dano do time, comparação de itens e a busca da melhor build (igual à força bruta sem cortes).

## Dados

### Data Dragon (Riot Games), patch fixado 16.23.1

```powershell
.venv\Scripts\python scripts/baixar_datadragon.py              # patch fixado
.venv\Scripts\python scripts/baixar_datadragon.py --ultima     # patch mais recente
```

| Arquivo | Conteúdo |
|---|---|
| `data/raw/<patch>/champion.json`, `item.json` | JSON original da Riot, sem alteração |
| `data/raw/<patch>/img/` | fotos dos campeões e ícones dos itens (fora do Git; sem elas o front usa a CDN da Riot) |
| `data/processed/campeoes.csv` | vida, armadura e RM base e por nível de cada campeão |
| `data/processed/itens.csv` | itens com Vida/Armadura/RM, preço e eficiência defensiva |
| `data/processed/valores_ouro.json` | `c_H`, `c_A`, `c_MR` do patch e os itens usados no cálculo |

### Banco de dados (SQLite)

Os cenários ficam em `data/cenarios.sqlite3` (criado na primeira execução; fora do Git).
Tabela `cenarios`:

| Coluna | Tipo | Descrição |
|---|---|---|
| `id` | INTEGER | chave primária |
| `criado_em` | TEXT | data/hora ISO 8601 |
| `nome` | TEXT | rótulo dado pela persona |
| `campeao`, `nivel` | TEXT, INTEGER | campeão (id do Data Dragon) e nível; vazios no modo manual |
| `H0`, `A0`, `MR` | REAL | vida, armadura e RM atuais (já com itens comprados) |
| `G` | REAL | orçamento de ouro |
| `p_f`, `p_m`, `p_v` | REAL | frações de dano físico, mágico e verdadeiro |
| `c_H`, `c_A` | REAL | ouro por ponto de vida e de armadura |
| `patch` | TEXT | patch dos dados |
| `x_otimo`, `ouro_armadura` | REAL | ouro ótimo em Vida e em Armadura |
| `H_otimo`, `A_otimo`, `f_otimo` | REAL | vida, armadura e vida efetiva no ótimo |
| `tipo` | TEXT | `interior` (ponto crítico) ou `borda` |

### Importar e exportar

- **Exportar:** botões "Exportar JSON" / "Exportar CSV" na tela, ou `GET /api/scenarios/export?formato=json`.
- **Importar:** botão "Importar…" na tela, ou:

  ```powershell
  curl.exe -F "arquivo=@data/exemplos/cenarios_exemplo.json" http://127.0.0.1:8000/api/scenarios/import
  ```

- Campos obrigatórios por cenário: `H0`, `A0`, `G`. Opcionais: `MR`, `p_f`, `p_m`, `p_v`, `c_H`, `c_A`,
  `nome`, `campeao`, `nivel`, `patch`, `criado_em`.
- O CSV aceita `,` ou `;` como separador e vírgula decimal (formato do Excel em português).
- **Os resultados são sempre recalculados na importação**: o sistema não confia nos números do arquivo.
  Linhas inválidas são relatadas (`{"linha": 2, "erro": "..."}`) sem impedir as demais.
- Exemplo pronto: [`data/exemplos/cenarios_exemplo.json`](data/exemplos/cenarios_exemplo.json) (6 cenários da persona Girrotinho).

### Logs

Cada requisição da API e cada otimização são registradas em `logs/app.log` (rotativo, 1 MB × 3 arquivos).

## Estrutura

```
backend/app/modelo.py   modelo matemático (SymPy) e otimização
backend/app/dados.py    leitura do snapshot do Data Dragon
backend/app/db.py       persistência dos cenários (SQLite)
backend/app/itens.py    itens reais: comparação e melhor build (versão discreta)
backend/app/main.py     API FastAPI, erros, logs e servidor do front
backend/tests/          testes (pytest)
frontend/               interface (HTML, CSS e JavaScript, sem framework)
scripts/                download do Data Dragon
data/                   snapshot raw/ e processed/, exemplos/ e o banco
notebooks/              experimentos SymPy reproduzíveis
docs/figuras/           figuras do notebook e capturas do sistema
docs/                   relatório (PDF/DOCX), guia de apresentação e fonte dos slides
docs/_gerador/          scripts que geram o relatório e o guia (python-docx + Word)
```

## Relatório, guia e slides

- `docs/Relatorio - Vida Efetivada.pdf`: relatório técnico (10 páginas) com contexto, persona, modelagem, resultados e referências.
- `docs/Guia de apresentacao - Vida Efetivada.pdf`: roteiro da apresentação, como explicar cada parte e perguntas prováveis.
- `docs/slides/`: fonte dos 12 slides (apresentação publicada como Artifact).

Para gerar de novo o relatório e o guia (precisa do Microsoft Word instalado):

```powershell
cd docs\_gerador
..\..\.venv\Scripts\python relatorio.py
..\..\.venv\Scripts\python guia.py
```

## Limitações

- Atributos tratados como contínuos e comprados "a granel"; itens reais são pacotes com efeitos passivos.
- Valores de ouro por atributo mudam a cada patch (aqui: 16.23.1).
- Ignora penetração de armadura, cura e escudos; a resistência mágica fica fixa.

## Licença

MIT (ver `LICENSE`). Dados de jogo © Riot Games, usados via Data Dragon; projeto acadêmico sem vínculo com a Riot Games.
