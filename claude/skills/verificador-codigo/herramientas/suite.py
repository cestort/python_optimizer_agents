"""Suite completa con la red cortada y en orden aleatorio, comparada con la línea base; nombra cada fallo nuevo.

Uso:
  suite.py --antes ARBOL_A --despues ARBOL_B --salida CARPETA [--python PY] [--semilla N] [--tope S]
           [--base base_fijo.xml[,base_aleatorio.xml]] [-- <argumentos de pytest>]
  suite.py --arbol ARBOL --salida CARPETA [--base …] [--python PY] [--semilla N] [--tope S] [-- …]
  suite.py --comparar A.xml B.xml [--base …] [--salida CARPETA]
  suite.py --autoprueba

ARBOL tiene que ser una copia del verificador (comun.copiar_arbol): las pruebas escriben donde quieren. Aun así,
sin caché de pytest (-p no:cacheprovider), sin .pyc y con cobertura e hypothesis en CARPETA.

Cada pasada: `python -m pytest -p no:cacheprovider -p corte_red --randomly-seed=N --junitxml=…` con la misma
semilla en los dos lados, así que el orden es el mismo si el conjunto de pruebas es el mismo. Si el intérprete no
tiene pytest-randomly, el orden NO es aleatorio: se dice y el código es 3.

Qué compara (por prueba, con su nombre):
- FALLO NUEVO: pasaba en la referencia y ahora falla o da error. La referencia es el antes y, si se da --base, también
  la línea base del preparador (P1): un fallo que ya estaba en la base no es nuevo, pero se lista aparte;
- DESAPARECIDA: estaba y ya no se recoge (una prueba borrada o que deja de cargar es un hallazgo);
- AHORA SALTADA o XFAIL: pasaba y ahora se salta;
- ARREGLADA: fallaba y ahora pasa. En un cambio que se declara sin efecto, también es un cambio de comportamiento;
- NUEVA: no estaba (se lista, no es hallazgo);
- INESTABLE: distinta entre las dos pasadas de la línea base (fija y aleatoria). Si una inestable falla, se nombra
  igual, marcada como inestable: nunca cuenta como verde.
Intentos de conexión cortados: se cuentan (CORTE_RED_REGISTRO).

Códigos: 0 sin fallos nuevos y todo medido · 1 fallos nuevos, desaparecidas, saltadas nuevas o arregladas · 2 uso ·
3 algo sin medir (sin pytest-randomly, 0 pruebas recogidas, sin junit) · 4 pytest no corrió, se colgó o agotó el tope.
"""
from __future__ import annotations

import sys
from pathlib import Path

from comun import (validar_argv, BIEN, FALLO, HALLAZGOS, SIN_MEDIR, USO, ahora_iso, autoprueba, carpeta_temporal, combinar,
                   arbol_seguro, ejecutar, entorno_aislado, escribir_json, leer_junit, paquetes_instalados, preparar_consola, salir)

MALOS = {"falla", "error"}


def pasada(arbol: Path, salida: Path, nombre: str, python: str, semilla: int, tope: float, args: list[str],
           aleatorio: bool = True) -> dict:
    salida.mkdir(parents=True, exist_ok=True)
    arbol = arbol_seguro(arbol, salida, nombre)
    env = entorno_aislado(salida / f"_entorno_{nombre}")
    registro_red = salida / f"red_cortada_{nombre}.log"
    registro_red.unlink(missing_ok=True)
    env["CORTE_RED_REGISTRO"] = str(registro_red)
    junit = salida / f"junit_{nombre}.xml"
    junit.unlink(missing_ok=True)
    orden = [python, "-m", "pytest", "-p", "no:cacheprovider", "-p", "corte_red",
             *([f"--randomly-seed={semilla}"] if aleatorio else []),
             f"--junitxml={junit}", "-q", "-o", "junit_family=xunit2", *args]
    r = ejecutar(orden, cwd=arbol, env=env, tope=tope, registro=salida / f"pytest_{nombre}.log",
                 aviso=f"suite en {arbol} ({nombre}, semilla {semilla}, tope {tope:.0f} s)")
    r["junit"] = str(junit) if junit.is_file() else None
    r["intentos_de_red"] = (registro_red.read_text(encoding="utf-8").splitlines() if registro_red.is_file() else [])
    r["resumen"] = next((l for l in reversed(r["salida"].splitlines()) if " in " in l and ("passed" in l or "failed" in l
                                                                                          or "error" in l)), "")
    return r


def comparar(ref: dict, nuevo: dict, base: list[dict] | None = None) -> dict:
    """ref y nuevo: {id: estado}. base: una o dos pasadas de la línea base del preparador."""
    base = base or []
    inestables = set()
    if len(base) >= 2:
        for k in set(base[0]) | set(base[1]):
            if base[0].get(k) != base[1].get(k):
                inestables.add(k)
    ya_fallaban = {k for b in base for k, v in b.items() if v in MALOS}
    r = {"fallos_nuevos": [], "fallos_que_ya_estaban_en_la_base": [], "desaparecidas": [], "ahora_saltadas": [],
         "arregladas": [], "nuevas": [], "inestables_en_la_base": sorted(inestables)}
    for k in sorted(set(ref) | set(nuevo)):
        a, b = ref.get(k), nuevo.get(k)
        marca = " [INESTABLE en la base]" if k in inestables else ""
        if a is None:
            r["nuevas"].append(f"{k} ({b})")
        elif b is None:
            r["desaparecidas"].append(f"{k} (era {a}){marca}")
        elif a not in MALOS and b in MALOS:
            (r["fallos_que_ya_estaban_en_la_base"] if k in ya_fallaban else r["fallos_nuevos"]).append(
                f"{k}: {a} → {b}{marca}")
        elif a == "pasa" and b in ("saltada", "xfail"):
            r["ahora_saltadas"].append(f"{k}: pasa → {b}{marca}")
        elif a in MALOS and b == "pasa":
            r["arregladas"].append(f"{k}: {a} → pasa{marca}")
    r["cuenta_ref"] = _cuenta(ref)
    r["cuenta_nuevo"] = _cuenta(nuevo)
    hallazgos = r["fallos_nuevos"] or r["desaparecidas"] or r["ahora_saltadas"] or r["arregladas"]
    r["codigo"] = HALLAZGOS if hallazgos else BIEN
    return r


def _cuenta(d: dict) -> dict:
    c = {}
    for v in d.values():
        c[v] = c.get(v, 0) + 1
    c["total"] = len(d)
    return c


def imprimir(r: dict, titulo: str) -> None:
    print(f"{titulo}: referencia {r['cuenta_ref']} · ahora {r['cuenta_nuevo']}")
    for clave, etiqueta in (("fallos_nuevos", "FALLO NUEVO"), ("desaparecidas", "DESAPARECIDA"),
                            ("ahora_saltadas", "AHORA SALTADA"), ("arregladas", "ARREGLADA (cambio de comportamiento)"),
                            ("fallos_que_ya_estaban_en_la_base", "falla, pero ya fallaba en la base"),
                            ("nuevas", "nueva")):
        for x in r[clave]:
            print(f"  {etiqueta}: {x}")
    if r["inestables_en_la_base"]:
        print(f"  inestables en la línea base: {len(r['inestables_en_la_base'])} (nunca cuentan como verde)")


def _leer_bases(texto: str | None) -> list[dict]:
    return [leer_junit(p) for p in texto.split(",")] if texto else []


def _autoprueba():
    base = {"t::a": "pasa", "t::b": "pasa", "t::c": "falla", "t::d": "pasa"}
    casos = [
        ("igual → 0", lambda: comparar(base, dict(base))["codigo"] == BIEN),
        ("una que pasa y ahora falla → FALLO NUEVO con su nombre",
         lambda: comparar(base, {**base, "t::a": "falla"})["fallos_nuevos"] == ["t::a: pasa → falla"]),
        ("una que desaparece → hallazgo",
         lambda: comparar(base, {k: v for k, v in base.items() if k != "t::b"})["desaparecidas"] != []),
        ("una que pasa y ahora se salta → hallazgo",
         lambda: comparar(base, {**base, "t::d": "saltada"})["codigo"] == HALLAZGOS),
        ("una que fallaba y ahora pasa → ARREGLADA (cambio)",
         lambda: comparar(base, {**base, "t::c": "pasa"})["arregladas"] != []),
        ("inestable en la base: se nombra y se marca",
         lambda: "INESTABLE" in comparar(base, {**base, "t::a": "falla"},
                                         [base, {**base, "t::a": "falla"}])["fallos_que_ya_estaban_en_la_base"][0]),
    ]
    # y una pasada real: una carpeta con una prueba que pasa y otra que intenta salir a la red
    tmp = carpeta_temporal("suite")
    (tmp / "arbol").mkdir()
    (tmp / "arbol" / "test_x.py").write_text(
        "import socket\n\ndef test_pasa():\n    assert 1 + 1 == 2\n\n"
        "def test_red():\n    s = socket.socket()\n    try:\n        s.connect(('192.0.2.1', 80))\n"
        "    except OSError as e:\n        assert 'corte_red' in str(e)\n    else:\n        assert False\n",
        encoding="utf-8")

    def real():
        p = pasada(tmp / "arbol", tmp / "salida", "x", sys.executable, 1, 120, [])
        j = leer_junit(p["junit"])
        escrito = [x.name for x in (tmp / "arbol").iterdir()]
        return (set(j.values()) == {"pasa"} and len(j) == 2 and len(p["intentos_de_red"]) == 1
                and escrito == ["test_x.py"])
    casos.append(("pasada real: 2 pasan, 1 intento de red cortado, nada escrito en el árbol", real))
    autoprueba(casos)


def main(argv):
    if "--autoprueba" in argv:
        _autoprueba()
    if {"-h", "--help"} & set(argv):
        print(__doc__)
        return BIEN
    validar_argv(argv)
    args = []
    if "--" in argv:
        i = argv.index("--")
        argv, args = argv[:i], argv[i + 1:]

    def op(n, d=None):
        return argv[argv.index(n) + 1] if n in argv and argv.index(n) + 1 < len(argv) else d

    bases = _leer_bases(op("--base"))
    if "--comparar" in argv:
        i = argv.index("--comparar")
        if len(argv) < i + 3:
            print(__doc__)
            return USO
        r = comparar(leer_junit(argv[i + 1]), leer_junit(argv[i + 2]), bases)
        imprimir(r, "comparación")
        if op("--salida"):
            escribir_json(Path(op("--salida")) / "suite.json", r)
        return r["codigo"]
    salida = op("--salida")
    if not salida or not (op("--arbol") or (op("--antes") and op("--despues"))):
        print(__doc__)
        return USO
    salida = Path(salida)
    python = op("--python", sys.executable)
    semilla = int(op("--semilla", "12345"))
    tope = float(op("--tope", "3600"))
    versiones = paquetes_instalados(python, ["pytest", "pytest-randomly", "pytest-cov", "hypothesis"])
    codigos = []
    avisos = []
    if not versiones.get("pytest"):
        salir(FALLO, f"{python} no tiene pytest")
    if not versiones.get("pytest-randomly"):
        avisos.append("pytest-randomly no está en ese intérprete: el orden NO es aleatorio (SIN MEDIR)")
        codigos.append(SIN_MEDIR)
    lados = [("antes", op("--antes")), ("despues", op("--despues"))] if op("--antes") else [("despues", op("--arbol"))]
    pasadas = {}
    for nombre, arbol in lados:
        p = pasada(Path(arbol), salida, nombre, python, semilla, tope, args, bool(versiones.get("pytest-randomly")))
        pasadas[nombre] = p
        print(f"  {nombre}: pytest salió con {p['codigo']} en {p['segundos']} s · {p['resumen']}"
              + (" · AGOTÓ EL TOPE" if p["agotado"] else "")
              + (f" · {len(p['intentos_de_red'])} intentos de red cortados" if p["intentos_de_red"] else ""))
        if p["agotado"] or p["codigo"] not in (0, 1, 5) or not p["junit"]:
            codigos.append(FALLO)
            avisos.append(f"{nombre}: pytest no terminó bien (código {p['codigo']}, junit "
                          f"{'sí' if p['junit'] else 'no'}): mira {salida / f'pytest_{nombre}.log'}")
        elif p["codigo"] == 5:
            codigos.append(SIN_MEDIR)
            avisos.append(f"{nombre}: 0 pruebas recogidas")
    if any(not p["junit"] for p in pasadas.values()):
        for a in avisos:
            print(f"AVISO: {a}")
        return combinar(*codigos)
    nuevo = leer_junit(pasadas["despues"]["junit"])
    if "antes" in pasadas:
        ref = leer_junit(pasadas["antes"]["junit"])
    elif bases:
        ref = bases[-1]
    else:
        salir(USO, "con --arbol hace falta --base (la línea base del preparador) para comparar")
    r = comparar(ref, nuevo, bases)
    r.update({"fecha": ahora_iso(), "semilla": semilla, "versiones": versiones, "avisos": avisos,
              "pasadas": {k: {x: v[x] for x in ("orden", "codigo", "segundos", "agotado", "junit", "resumen",
                                                "intentos_de_red")} for k, v in pasadas.items()}})
    imprimir(r, "suite")
    for a in avisos:
        print(f"AVISO: {a}")
    codigo = combinar(r["codigo"], *codigos)
    r["codigo"] = codigo
    escribir_json(salida / "suite.json", r)
    return codigo


if __name__ == "__main__":
    preparar_consola()
    sys.exit(main(sys.argv[1:]))
