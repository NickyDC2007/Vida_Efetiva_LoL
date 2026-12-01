"""Testes do modelo: SymPy x fórmula fechada x força bruta."""
import random

import pytest
import sympy as sp

from backend.app import modelo as m


# ---------------------------------------------------------------- Versão 1
def test_exemplo_do_enunciado_valores_exatos():
    # c_H = 400/150 = 2,6667 exato -> o campeão já está equilibrado -> meio a meio
    p = m.Parametros(H0=1500, A0=100, G=1000)
    assert m.otimizar(p).x_otimo == pytest.approx(500.0)


def test_exemplo_do_enunciado_c_h_arredondado():
    # com c_H = 2,67 (valor arredondado da LoL Wiki) dá os 497,5 do rascunho
    p = m.Parametros(H0=1500, A0=100, G=1000, c_H=2.67)
    assert m.otimizar(p).x_otimo == pytest.approx(497.5)
    assert m.x_otimo_fechado_v1(p) == pytest.approx(497.5)


def test_segunda_derivada_v1_e_constante_negativa():
    # f''(x) = -2 / (100 c_H c_A) -> f côncava -> ponto crítico é máximo global
    esperado = -2 / (100 * m.cH * m.cA)
    assert sp.simplify(m.d2f_v1 - esperado) == 0


def test_forma_fechada_simbolica_v1():
    esperado = (m.G + m.cA * (100 + m.A0) - m.cH * m.H0) / 2
    assert sp.simplify(m.x_estrela_v1 - esperado) == 0


def test_condicao_de_equilibrio_no_otimo_v1():
    # No ótimo interior: c_H * H = c_A * (100 + A)
    p = m.Parametros(H0=1200, A0=60, G=2500)
    r = m.otimizar(p)
    assert r.tipo == "interior"
    assert p.c_H * r.H_otimo == pytest.approx(p.c_A * (100 + r.A_otimo))


def test_ganhos_marginais_iguais_no_otimo():
    p = m.Parametros(H0=1800, A0=70, MR=50, G=3000, p_f=0.6, p_m=0.3, p_v=0.1)
    r = m.otimizar(p)
    assert r.tipo == "interior"
    g = m.ganho_por_ouro(p, r.H_otimo, r.A_otimo)
    assert g["vida"] == pytest.approx(g["armadura"], rel=1e-6)


# ------------------------------------------------------------ Bordas
def test_muita_vida_compra_so_armadura():
    p = m.Parametros(H0=4000, A0=40, G=1500)
    r = m.otimizar(p)
    assert r.x_otimo == 0 and r.tipo == "borda"


def test_muita_armadura_compra_so_vida():
    p = m.Parametros(H0=800, A0=250, G=1500)
    r = m.otimizar(p)
    assert r.x_otimo == p.G and r.tipo == "borda"


def test_sem_dano_fisico_armadura_e_inutil():
    p = m.Parametros(H0=2000, A0=80, MR=50, G=2000, p_f=0.0, p_m=1.0, p_v=0.0)
    assert m.otimizar(p).x_otimo == p.G


def test_orcamento_zero():
    r = m.otimizar(m.Parametros(H0=1000, A0=50, G=0))
    assert r.x_otimo == 0


# ------------------------------------------- Versão 2 contém a Versão 1
def test_misto_com_pf_1_igual_a_v1():
    rng = random.Random(42)
    for _ in range(50):
        p = m.Parametros(H0=rng.uniform(500, 4000), A0=rng.uniform(0, 250),
                         G=rng.uniform(0, 6000))
        assert m.otimizar(p).x_otimo == pytest.approx(m.x_otimo_fechado_v1(p), abs=1e-6)


def test_pontos_criticos_batem_com_sympy_solve():
    vals = dict(H0=1800, A0=70, MR=50, G=3000, c_H=m.C_H_PADRAO, c_A=m.C_A_PADRAO,
                p_f=0.6, p_m=0.3, p_v=0.1)
    p = m.Parametros(**vals)
    subs = {m.H0: vals["H0"], m.A0: vals["A0"], m.MR: vals["MR"], m.G: vals["G"],
            m.cH: sp.Rational(400, 150), m.cA: 20,
            m.pf: sp.Rational(6, 10), m.pm: sp.Rational(3, 10), m.pv: sp.Rational(1, 10)}
    raizes = [float(r) for r in sp.solve(m.df_expr.subs(subs), m.x)
              if r.is_real and 0 < r < vals["G"]]
    assert sorted(raizes) == pytest.approx(m.pontos_criticos(p))


# ------------------------------------------ SymPy x força bruta (referência)
@pytest.mark.parametrize("semente", range(300))
def test_sympy_igual_forca_bruta(semente):
    rng = random.Random(semente)
    a, b = sorted([rng.random(), rng.random()])
    p = m.Parametros(
        H0=rng.uniform(500, 5000), A0=rng.uniform(0, 300), MR=rng.uniform(0, 200),
        G=rng.uniform(100, 8000), p_f=a, p_m=b - a, p_v=1 - b,
    )
    r = m.otimizar(p)
    xb, fb = m.forca_bruta(p, passo=1.0)
    # o ótimo exato nunca é pior que a melhor tentativa da força bruta...
    assert r.f_otimo >= fb - 1e-9 * fb
    # ...e a força bruta chega a menos de 1 de ouro do x* exato
    assert abs(r.x_otimo - xb) <= 1.0 + 1e-9


# ------------------------------------------------------- Erros de entrada
@pytest.mark.parametrize("kwargs, trecho", [
    (dict(H0=1000, A0=50, G=-1), "negativo"),
    (dict(H0=0, A0=50, G=100), "vida atual"),
    (dict(H0=1000, A0=-5, G=100), "negativas"),
    (dict(H0=1000, A0=50, G=100, p_f=0.5, p_m=0.2, p_v=0.2), "somar 1"),
    (dict(H0=1000, A0=50, G=100, p_f=1.2, p_m=0, p_v=-0.2), "entre 0 e 1"),
])
def test_validacao(kwargs, trecho):
    with pytest.raises(ValueError, match=trecho):
        m.otimizar(m.Parametros(**kwargs))


def test_sensibilidade_monotona_em_pf():
    # quanto mais dano físico, mais vale a armadura -> x* (ouro em vida) não aumenta
    p = m.Parametros(H0=2000, A0=80, MR=60, G=3000, p_f=0.5, p_m=0.4, p_v=0.1)
    xs = [s["x_otimo"] for s in m.sensibilidade_pf(p, n=41)]
    assert all(x2 <= x1 + 1e-6 for x1, x2 in zip(xs, xs[1:]))
