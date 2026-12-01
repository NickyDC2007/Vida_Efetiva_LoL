"""
Modelo matemático: como dividir o ouro entre Vida (HP) e Armadura
para maximizar a vida efetiva de um campeão.

Ideia geral (analogia):
    HP é o tamanho do tanque de gasolina; armadura é a economia do motor.
    Os dois se MULTIPLICAM, por isso vale a pena equilibrar.

Variável de decisão:
    x = ouro gasto em Vida, com x no intervalo [0, G].
    O resto, G - x, vai para Armadura.

    H(x) = H0 + x / c_H          (vida depois da compra)
    A(x) = A0 + (G - x) / c_A    (armadura depois da compra)

Função objetivo (vida efetiva mista, LoL Wiki):

                          H(x)
    f(x) = -------------------------------------------
            p_f / (1 + A/100) + p_m / (1 + MR/100) + p_v

    p_f, p_m, p_v = fração do dano inimigo que é física, mágica e verdadeira.

    Caso particular (Versão 1, só dano físico): p_f = 1, p_m = p_v = 0
        f(x) = H(x) * (1 + A(x)/100)

Como o ótimo é encontrado (é isso que o relatório descreve):
    1. O SymPy deriva f(x) simbolicamente e obtém f'(x) e f''(x).
    2. Pontos críticos: raízes de f'(x) = 0 dentro de (0, G).
       O numerador de f'(x) é um polinômio de grau <= 2 em x, então
       existem no máximo 2 pontos críticos.
    3. Teorema de Weierstrass: f é contínua no intervalo fechado [0, G],
       logo tem máximo global, que está num ponto crítico OU numa borda.
       Avaliamos f em todos os candidatos e escolhemos o maior.
    4. Classificação: teste da 2ª derivada (f'' < 0 => máximo local)
       e teste da 1ª derivada (f' muda de + para -).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import sympy as sp

# ---------------------------------------------------------------------------
# Valores de referência em ouro (LoL Wiki / itens básicos da loja).
# O script scripts/baixar_datadragon.py recalcula esses valores a partir do
# patch fixado e grava em data/processed/valores_ouro.json.
#   Cristal de Rubi:  400 de ouro -> 150 de vida      => 2,667 ouro/HP
#   Armadura de Pano: 300 de ouro ->  15 de armadura  => 20 ouro/armadura
# ---------------------------------------------------------------------------
C_H_PADRAO = 400 / 150
C_A_PADRAO = 300 / 15

# ---------------------------------------------------------------------------
# 1. Parte simbólica (SymPy) - feita uma única vez, ao importar o módulo
# ---------------------------------------------------------------------------
x = sp.Symbol("x", real=True)
H0, A0, MR, G = sp.symbols("H_0 A_0 MR G", positive=True)
cH, cA = sp.symbols("c_H c_A", positive=True)
pf, pm, pv = sp.symbols("p_f p_m p_v", nonnegative=True)

H_expr = H0 + x / cH
A_expr = A0 + (G - x) / cA

# Versão 1 (só físico) - usada para mostrar a forma fechada no relatório.
f_v1 = H_expr * (1 + A_expr / 100)
df_v1 = sp.simplify(sp.diff(f_v1, x))
d2f_v1 = sp.simplify(sp.diff(f_v1, x, 2))
x_estrela_v1 = sp.simplify(sp.solve(sp.Eq(df_v1, 0), x)[0])

# Versão 2 (dano misto) - é a função usada pelo sistema.
f_expr = H_expr / (pf / (1 + A_expr / 100) + pm / (1 + MR / 100) + pv)
df_expr = sp.diff(f_expr, x)
d2f_expr = sp.diff(f_expr, x, 2)

# Pontos críticos: f'(x) = 0  <=>  numerador de f'(x) = 0.
# (O denominador é um quadrado, sempre positivo no domínio.)
_num_df, _den_df = sp.fraction(sp.together(df_expr))
_coefs_num_df = sp.Poly(sp.expand(_num_df), x).all_coeffs()  # grau <= 2

_ARGS = (x, H0, A0, MR, G, cH, cA, pf, pm, pv)
_f = sp.lambdify(_ARGS, f_expr, "numpy")
_df = sp.lambdify(_ARGS, df_expr, "numpy")
_d2f = sp.lambdify(_ARGS, d2f_expr, "numpy")
_coefs = sp.lambdify(_ARGS[1:], _coefs_num_df, "numpy")

# Vida efetiva em função de H e A (para os "ganhos por ouro" marginais).
Hs, As = sp.symbols("H A", positive=True)
E_HA = Hs / (pf / (1 + As / 100) + pm / (1 + MR / 100) + pv)
_dE_dH = sp.lambdify((Hs, As, MR, pf, pm, pv), sp.diff(E_HA, Hs), "numpy")
_dE_dA = sp.lambdify((Hs, As, MR, pf, pm, pv), sp.diff(E_HA, As), "numpy")


# ---------------------------------------------------------------------------
# 2. Entrada e saída
# ---------------------------------------------------------------------------
@dataclass
class Parametros:
    """Dados que a persona informa (ou que vêm do campeão escolhido)."""

    H0: float  # vida atual
    A0: float  # armadura atual
    G: float  # orçamento de ouro
    MR: float = 0.0  # resistência mágica atual (fica fixa)
    p_f: float = 1.0  # fração de dano físico
    p_m: float = 0.0  # fração de dano mágico
    p_v: float = 0.0  # fração de dano verdadeiro
    c_H: float = C_H_PADRAO  # ouro por ponto de vida
    c_A: float = C_A_PADRAO  # ouro por ponto de armadura

    def validar(self) -> None:
        """Levanta ValueError com mensagem clara se algo estiver fora do domínio."""
        if self.G < 0:
            raise ValueError("O orçamento de ouro (G) não pode ser negativo.")
        if self.H0 <= 0:
            raise ValueError("A vida atual (H0) precisa ser maior que zero.")
        if self.A0 < 0 or self.MR < 0:
            raise ValueError(
                "Armadura e resistência mágica negativas não são suportadas "
                "(a fórmula de vida efetiva muda nesse caso)."
            )
        if self.c_H <= 0 or self.c_A <= 0:
            raise ValueError("Os custos em ouro (c_H, c_A) precisam ser positivos.")
        for nome, p in (("p_f", self.p_f), ("p_m", self.p_m), ("p_v", self.p_v)):
            if not 0 <= p <= 1:
                raise ValueError(f"A fração {nome} precisa estar entre 0 e 1.")
        if abs(self.p_f + self.p_m + self.p_v - 1) > 1e-6:
            raise ValueError(
                "As frações de dano precisam somar 1 (100%): "
                f"p_f + p_m + p_v = {self.p_f + self.p_m + self.p_v:.4f}."
            )

    def _valores(self) -> tuple:
        return (self.H0, self.A0, self.MR, self.G, self.c_H, self.c_A,
                self.p_f, self.p_m, self.p_v)


@dataclass
class Candidato:
    x: float
    f: float
    origem: str  # "ponto crítico" ou "borda"


@dataclass
class Resultado:
    x_otimo: float  # ouro em Vida
    ouro_armadura: float  # G - x*
    H_otimo: float
    A_otimo: float
    f_otimo: float  # vida efetiva no ótimo
    df_otimo: float  # f'(x*)
    d2f_otimo: float  # f''(x*)
    tipo: str  # "interior" ou "borda"
    classificacao: str
    candidatos: list[Candidato]
    comparacao: dict[str, float]  # f nas estratégias "ingênuas"
    ganho_por_ouro_inicial: dict[str, float]  # dE/d(ouro) antes de comprar
    justificativa: list[str] = field(default_factory=list)
    ganho_por_ouro_otimo: dict[str, float] = field(default_factory=dict)  # dE/d(ouro) no ótimo

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# 3. Funções numéricas
# ---------------------------------------------------------------------------
def vida_efetiva(H: float, A: float, MR: float, p_f: float, p_m: float, p_v: float) -> float:
    """Vida efetiva mista para um estado (H, A, MR) qualquer (usada para itens reais)."""
    return H / (p_f / (1 + A / 100) + p_m / (1 + MR / 100) + p_v)


def f(p: Parametros, xv):
    """Vida efetiva f(x). Aceita número ou array do numpy."""
    return _f(xv, *p._valores())


def df(p: Parametros, xv):
    """Primeira derivada f'(x)."""
    return _df(xv, *p._valores())


def d2f(p: Parametros, xv):
    """Segunda derivada f''(x)."""
    return _d2f(xv, *p._valores())


def pontos_criticos(p: Parametros) -> list[float]:
    """Raízes reais de f'(x) = 0 estritamente dentro de (0, G)."""
    coefs = np.array([float(c) for c in _coefs(*p._valores())], dtype=float)
    if np.allclose(coefs, 0):
        return []  # f constante: qualquer x serve; tratamos pelas bordas
    raizes = np.roots(coefs)
    criticos = []
    for r in raizes:
        if abs(r.imag) < 1e-9 * max(1.0, abs(r.real)) and 0 < r.real < p.G:
            criticos.append(float(r.real))
    return sorted(criticos)


def equacao_pontos_criticos(p: Parametros) -> list[float]:
    """Coeficientes [a, b, c] da equação  a·x² + b·x + c = 0  equivalente a f'(x) = 0.

    É o numerador de f'(x) com os números da persona. Dividimos tudo pelo maior
    coeficiente (em módulo) só para os números ficarem legíveis; as raízes não mudam.
    Com p_f = 1 o termo em x² some e a equação vira de 1º grau.
    """
    coefs = [float(c) for c in _coefs(*p._valores())]
    escala = max((abs(c) for c in coefs), default=0.0)
    if escala == 0:
        return [0.0, 0.0, 0.0]
    coefs = [c / escala for c in coefs]
    return [0.0] * (3 - len(coefs)) + coefs


def _br(v: float, casas: int = 0) -> str:
    """Formata número no padrão brasileiro: 2188.9 -> '2.188,9'."""
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _sinal(v: float, tol: float = 1e-12) -> str:
    return "+" if v > tol else ("-" if v < -tol else "0")


def classificar(p: Parametros, xc: float) -> str:
    """Testes da 1ª e 2ª derivada num ponto crítico interior."""
    segunda = float(d2f(p, xc))
    delta = max(1e-3, 1e-4 * p.G)
    antes = _sinal(float(df(p, xc - delta)))
    depois = _sinal(float(df(p, xc + delta)))
    if segunda < -1e-12:
        teste2 = "f''(x*) < 0 → máximo local (concavidade para baixo)"
    elif segunda > 1e-12:
        teste2 = "f''(x*) > 0 → mínimo local (concavidade para cima)"
    else:
        teste2 = "f''(x*) = 0 → teste da 2ª derivada inconclusivo"
    teste1 = f"f' passa de ({antes}) para ({depois})"
    if antes == "+" and depois == "-":
        teste1 += " → máximo local"
    elif antes == "-" and depois == "+":
        teste1 += " → mínimo local"
    return f"{teste2}; {teste1}"


def ganho_por_ouro(p: Parametros, H: float, A: float) -> dict[str, float]:
    """Quanto de vida efetiva 1 de ouro rende em Vida e em Armadura num estado (H, A).

    f'(x) é exatamente a diferença entre esses dois ganhos:
        f'(x) = ganho_vida - ganho_armadura
    No ótimo interior eles ficam IGUAIS (nenhum ouro "rende mais" no outro lado).
    """
    gv = float(_dE_dH(H, A, p.MR, p.p_f, p.p_m, p.p_v)) / p.c_H
    ga = float(_dE_dA(H, A, p.MR, p.p_f, p.p_m, p.p_v)) / p.c_A
    return {"vida": gv, "armadura": ga}


def otimizar(p: Parametros) -> Resultado:
    """Encontra o x* que maximiza f no intervalo [0, G] e explica a escolha."""
    p.validar()

    criticos = pontos_criticos(p)
    candidatos = [Candidato(xc, float(f(p, xc)), "ponto crítico") for xc in criticos]
    candidatos.append(Candidato(0.0, float(f(p, 0.0)), "borda"))
    if p.G > 0:
        candidatos.append(Candidato(float(p.G), float(f(p, p.G)), "borda"))

    melhor = max(candidatos, key=lambda c: c.f)
    xo = melhor.x
    tipo = "interior" if melhor.origem == "ponto crítico" else "borda"

    H_o = p.H0 + xo / p.c_H
    A_o = p.A0 + (p.G - xo) / p.c_A
    f_o = melhor.f
    df_o = float(df(p, xo))
    d2f_o = float(d2f(p, xo))

    comparacao = {
        "tudo_em_vida": float(f(p, p.G)),
        "tudo_em_armadura": float(f(p, 0.0)),
        "meio_a_meio": float(f(p, p.G / 2)),
        "otimo": f_o,
    }
    ganho_ini = ganho_por_ouro(p, p.H0, p.A0)

    # ---- Justificativa em linguagem simples ----
    just: list[str] = []
    if p.G == 0:
        classificacao = "Orçamento zero: não há o que dividir."
        just.append("Com G = 0 o domínio é só o ponto x = 0.")
    elif tipo == "interior":
        classificacao = "Máximo global no interior do intervalo. " + classificar(p, xo)
        ganho_o = ganho_por_ouro(p, H_o, A_o)
        just += [
            f"Resolvendo f'(x) = 0 encontramos o ponto crítico x* = {_br(xo, 1)} de ouro.",
            f"No ponto ótimo, 1 de ouro em Vida rende {_br(ganho_o['vida'], 3)} de vida efetiva "
            f"e 1 de ouro em Armadura rende {_br(ganho_o['armadura'], 3)}: os dois ficam iguais, "
            "por isso não compensa mover ouro de um lado para o outro.",
            classificar(p, xo) + ".",
            "Comparando com as bordas (x = 0 e x = G), o ponto crítico tem o maior f(x), "
            "então é o máximo global (Teorema de Weierstrass: f contínua em intervalo fechado).",
        ]
    else:
        lado = "Armadura" if xo == 0 else "Vida"
        classificacao = (
            f"Máximo global na borda x = {_br(xo, 0)}: todo o ouro vai para {lado}."
        )
        if not criticos:
            sinal = "negativa" if xo == 0 else "positiva"
            just += [
                "A equação f'(x) = 0 não tem solução dentro de (0, G).",
                f"Sem raízes, f'(x) não troca de sinal: ela é {sinal} em todo o intervalo, "
                f"ou seja, cada ouro a mais em {lado} sempre aumenta a vida efetiva.",
            ]
        else:
            for xc in criticos:
                just.append(
                    f"Ponto crítico em x = {_br(xc, 1)} (f = {_br(float(f(p, xc)), 0)}): "
                    f"{classificar(p, xc)}."
                )
            just.append("Mas a borda tem f(x) maior que o(s) ponto(s) crítico(s).")
        just.append(f"Por isso o ótimo é a borda x = {_br(xo, 0)} (teste dos extremos).")
    if p.G > 0:
        ref = comparacao["meio_a_meio"]
        ganho_pct = 100 * (f_o - ref) / ref if ref else 0.0
        just.append(
            f"Vida efetiva no ótimo: {_br(f_o, 0)} (vs. {_br(ref, 0)} dividindo meio a meio, "
            f"+{_br(ganho_pct, 1)}%)."
        )

    return Resultado(
        x_otimo=xo,
        ouro_armadura=float(p.G - xo),
        H_otimo=H_o,
        A_otimo=A_o,
        f_otimo=f_o,
        df_otimo=df_o,
        d2f_otimo=d2f_o,
        tipo=tipo,
        classificacao=classificacao,
        candidatos=candidatos,
        comparacao=comparacao,
        ganho_por_ouro_inicial=ganho_ini,
        justificativa=just,
        ganho_por_ouro_otimo=ganho_por_ouro(p, H_o, A_o),
    )


def curva(p: Parametros, n: int = 201) -> dict[str, list[float]]:
    """Pontos (x, f(x)) para desenhar o gráfico."""
    xs = np.linspace(0, p.G, n) if p.G > 0 else np.array([0.0])
    return {"x": xs.tolist(), "f": np.asarray(f(p, xs), dtype=float).tolist()}


def forca_bruta(p: Parametros, passo: float = 1.0) -> tuple[float, float]:
    """Solução de referência: testa f(x) a cada `passo` de ouro."""
    p.validar()
    xs = np.append(np.arange(0, p.G, passo), p.G)
    fs = np.asarray(f(p, xs), dtype=float)
    i = int(np.argmax(fs))
    return float(xs[i]), float(fs[i])


def sensibilidade_pf(p: Parametros, n: int = 21) -> list[dict[str, float]]:
    """Como x* muda quando a fração de dano físico p_f varia de 0 a 1.

    O restante (1 - p_f) é dividido entre mágico e verdadeiro na mesma
    proporção que a persona informou (se ela não informou, vai tudo para mágico).
    """
    resto = p.p_m + p.p_v
    prop_m = p.p_m / resto if resto > 0 else 1.0
    saida = []
    for pf_i in np.linspace(0, 1, n):
        q = Parametros(**{**asdict(p), "p_f": float(pf_i),
                          "p_m": float((1 - pf_i) * prop_m),
                          "p_v": float((1 - pf_i) * (1 - prop_m))})
        r = otimizar(q)
        saida.append({"p_f": float(pf_i), "x_otimo": r.x_otimo, "f_otimo": r.f_otimo})
    return saida


def x_otimo_fechado_v1(p: Parametros) -> float:
    """Fórmula fechada da Versão 1 (só físico), já cortada para [0, G].

        x* = [G + c_A (100 + A0) - c_H H0] / 2
    """
    bruto = (p.G + p.c_A * (100 + p.A0) - p.c_H * p.H0) / 2
    return float(min(max(bruto, 0.0), p.G))


def formulas_latex() -> dict[str, str]:
    """Fórmulas simbólicas (Versão 1) para a seção 'Como a solução foi escolhida'."""
    return {
        "f": sp.latex(f_v1),
        "df": sp.latex(df_v1),
        "d2f": sp.latex(d2f_v1),
        "x_estrela": sp.latex(x_estrela_v1),
        "f_misto": sp.latex(f_expr),
    }
