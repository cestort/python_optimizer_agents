"""Genera las reglas propias de semgrep que dependen de la tabla única de comun_seguridad.py: una regla taint por familia
de SUMIDEROS (las mismas fuentes, saneadores y sumideros que usa flujo.py en por_defecto.py) y las de secretos y
controles, con las mismas expresiones de nombres (RE_SECRETO, SEGMENTOS_ETIQUETA, RE_CONTROL…).

  python generar_reglas.py            escribe reglas/<id>.yaml (los ficheros de casos <id>.py se escriben a mano)
  python generar_reglas.py --comprobar   0 si los .yaml de reglas/ son los que salen de la tabla; 1 si no
  python generar_reglas.py --autoprueba  comprueba que una tabla cambiada da otra regla (y la buena, la misma)

Lo que la tabla marca como «sin_fuente» (una orden de shell que no es un literal, aunque no se vea de dónde viene) lo
hace por_defecto.py; en semgrep lo cubren bandit (B602, B605) y ruff (S602, S605).

Códigos: 0 bien · 1 desfasadas (--comprobar) · 2 uso · 4 fallo.
"""
from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import comun_seguridad as cs  # noqa: E402

REGLAS = AQUI.parent / "reglas"
CABECERA = "# GENERADA por herramientas/generar_reglas.py desde comun_seguridad.py: no la edites a mano.\n"


def q(texto: str) -> str:
    """Una cadena YAML entre comillas simples."""
    return "'" + texto.replace("'", "''") + "'"


def alternativa(lista) -> str:
    return "^(" + "|".join(lista) + ")$"


def mensaje(texto: str, sangria: int = 6) -> str:
    palabras, lineas, actual = texto.split(), [], ""
    for p in palabras:
        if len(actual) + len(p) + 1 > 110 - sangria:
            lineas.append(actual)
            actual = p
        else:
            actual = f"{actual} {p}".strip()
    lineas.append(actual)
    return "\n".join(" " * sangria + x for x in lineas)


def fuentes(fam: dict) -> list[str]:
    L = [
        "      - patterns:",
        "          - pattern-either:",
        "              - pattern: $REQ.$ATTR",
        "              - pattern: $OBJ.$REQ.$ATTR",
        "          - metavariable-regex:",
        "              metavariable: $REQ",
        f"              regex: {q(alternativa(cs.NOMBRES_PETICION))}",
        "          - metavariable-regex:",
        "              metavariable: $ATTR",
        f"              regex: {q(alternativa(cs.ATRIBUTOS_FUENTE))}",
        "      - patterns:",
        "          - pattern: $REQ.$METODO(...)",
        "          - metavariable-regex:",
        "              metavariable: $REQ",
        f"              regex: {q(alternativa(cs.NOMBRES_PETICION))}",
        "          - metavariable-regex:",
        "              metavariable: $METODO",
        f"              regex: {q(alternativa(cs.METODOS_FUENTE))}",
        "      - patterns:",
        "          - pattern-inside: |",
        "              @$APP.$RUTA(...)",
        "              def $F(..., $P, ...):",
        "                  ...",
        "          - metavariable-regex:",
        "              metavariable: $RUTA",
        f"              regex: {q(alternativa(cs.METODOS_RUTA))}",
        "          - metavariable-regex:",
        "              metavariable: $P",
        f"              regex: {q('^(?!(' + '|'.join(cs.NOMBRES_PETICION + ['self', 'cls', 'db', 'session']) + ')$).*')}",
        "          - pattern: $P",
    ]
    for f in fam.get("fuentes_extra", []):
        L.append(f"      - pattern: {f}(...)")
    return L


def saneadores(fam: dict) -> list[str]:
    L = []
    if fam.get("saneadores"):
        L.append("      - pattern-either:")
        L += [f"          - pattern: {s}(...)" for s in fam["saneadores"]]
    if fam.get("comprobaciones"):
        L += ["      - patterns:",
              "          - pattern: $LISTA.get(...)",
              "          - metavariable-regex:",
              "              metavariable: $LISTA",
              "              regex: '^[A-Z][A-Z0-9_]*$'"]
        L += ["      - by-side-effect: true",
              "        patterns:",
              "          - pattern-either:",
              "              - pattern: $COMPRUEBA($X, ...)",
              "              - pattern: $MOD.$COMPRUEBA($X, ...)",
              "              - pattern: $COMPRUEBA([..., $X, ...])",
              "              - pattern: $MOD.$COMPRUEBA([..., $X, ...])",
              "              - pattern: $COMPRUEBA($X, ...).$ATRIBUTO",
              "              - pattern: $MOD.$COMPRUEBA($X, ...).$ATRIBUTO",
              "          - metavariable-regex:",
              "              metavariable: $COMPRUEBA",
              # commonpath va en su propio bloque: aquí taparía al explícito (medido con semgrep 1.189)
              f"              regex: {q('(?i)' + cs.RE_COMPROBACION.replace('|commonpath', ''))}",
              "          - focus-metavariable: $X",
              # los métodos que comprueban su receptor, sin condición sobre $COMPRUEBA
              "      - by-side-effect: true",
              "        patterns:",
              "          - pattern-either:",
              *[f"              - pattern: $X.{m}(...)" for m in cs.METODOS_COMPROBACION_RECEPTOR],
              "          - focus-metavariable: $X",
              # medido con semgrep 1.189: el patrón explícito no puede ir con la condición sobre $COMPRUEBA (una
              # metavariable sin ligar la anula), y «x in LISTA» con x una expresión deshace otros saneadores
              "      - by-side-effect: true",
              "        patterns:",
              "          - pattern-either:",
              "              - pattern: os.path.commonpath([..., $X, ...])",
              "              - pattern: commonpath([..., $X, ...])",
              "          - focus-metavariable: $X",
              "      - by-side-effect: true",
              "        patterns:",
              "          - pattern-either:",
              "              - pattern: $X in $LISTA",
              "              - pattern: $X not in $LISTA",
              "          - metavariable-regex:",
              "              metavariable: $X",
              "              regex: '^[A-Za-z_][A-Za-z0-9_]*$'",
              "          - focus-metavariable: $X"]
    return L


def nombres_de(entrada: str) -> list[str]:
    """«send_file» casa también con flask.send_file; «open», solo con open (las exactas de flujo.py)."""
    import flujo
    if "." in entrada or entrada in flujo.EXACTAS:
        return [entrada]
    return [entrada, f"$MODULO.{entrada}"]


def sumideros(fam: dict) -> list[str]:
    import flujo
    L = ["      - patterns:", "          - pattern-either:"]
    claves = fam.get("palabras_clave", flujo.CLAVES_DEFECTO)
    especiales = []
    for entrada in fam.get("llamadas", []):
        if entrada == "yaml.load":
            especiales.append(entrada)
            continue
        for n in nombres_de(entrada):
            L.append(f"              - pattern: {n}($X, ...)")
            L += [f"              - pattern: {n}(..., {k}=$X, ...)" for k in claves]
    for entrada in fam.get("con_shell", []):
        L.append(f"              - pattern: {entrada}($X, ..., shell=True, ...)")
    for m in fam.get("metodos", []):
        L.append(f"              - pattern: $X.{m}(...)")
    for m in fam.get("metodos_argumento", []):
        L.append(f"              - pattern: $RECEPTOR.{m}($X, ...)")
    for llamada, nombres in fam.get("palabras_clave_de", {}).items():
        for n in nombres:
            L.append(f"              - pattern: {llamada}(..., {n}=$X, ...)")
    L.append("          - focus-metavariable: $X")
    if len(L) == 3:                   # sin patrones en el primer bloque
        L = []
    if fam.get("metodos_cliente"):
        L += ["      - patterns:",
              "          - pattern-either:"]
        L += [f"              - pattern: $CLIENTE.{m}($X, ...)" for m in fam["metodos_cliente"]]
        L += ["          - metavariable-regex:",
              "              metavariable: $CLIENTE",
              f"              regex: {q(flujo.CLIENTES.pattern)}",
              "          - focus-metavariable: $X"]
    for entrada in especiales:
        L += ["      - patterns:",
              f"          - pattern: {entrada}($X, ...)",
              f"          - pattern-not: {entrada}(..., Loader=$MOD.SafeLoader, ...)",
              f"          - pattern-not: {entrada}(..., Loader=SafeLoader, ...)",
              f"          - pattern-not: {entrada}(..., Loader=$MOD.CSafeLoader, ...)",
              "          - focus-metavariable: $X"]
    return L


def regla_taint(ident: str, fam: dict) -> str:
    L = [CABECERA.rstrip(), "rules:", f"  - id: {ident}", "    languages: [python]",
         f"    severity: {fam.get('severidad', 'WARNING')}", "    mode: taint", "    message: >-",
         mensaje(fam["mensaje"]), "    metadata:", f"      categoria: {fam['categoria']}", "      familia: flujo",
         "      category: security", "      confidence: MEDIUM", "      impact: HIGH", "      likelihood: MEDIUM",
         "      generada_de: comun_seguridad.SUMIDEROS", "    pattern-sources:"]
    L += fuentes(fam)
    san = saneadores(fam)
    if san:
        L += ["    pattern-sanitizers:"] + san
    L += ["    pattern-sinks:"] + sumideros(fam)
    return "\n".join(L) + "\n"


def regex_nombre_secreto() -> str:
    etiquetas = "|".join(sorted(cs.SEGMENTOS_ETIQUETA))
    return f"(?i)^(?!.*(^|_)({etiquetas})(_|$))(?!.*{cs.RE_NO_SECRETO}).*{cs.RE_SECRETO}.*$"


def regex_valor_secreto() -> str:
    protocolo = "|".join(sorted(cs.PALABRAS_DE_PROTOCOLO))
    return (r"^(?!https?://|/|\{|<|%\(|\$|\.|#)(?![a-z0-9]+(_[a-z0-9]+)+$)(?![A-Z][A-Z0-9_]+$)"
            r"(?![A-Za-z]+(-[A-Za-z]+)+$)(?![A-Za-z]{1,19}$)(?i:(?!(" + protocolo + r")$))\S{6,}$")


def regla_secreto_escrito() -> str:
    return CABECERA + f"""rules:
  - id: secreto-escrito-en-el-codigo
    languages: [python]
    severity: ERROR
    message: >-
      «$K» guarda un valor con pinta de secreto escrito en el código. Quien tenga el repositorio (o una copia)
      tiene el secreto. Léelo de una variable de entorno o de un gestor de secretos, sin valor de reserva.
    metadata:
      categoria: C5
      familia: por_defecto
      category: security
      confidence: MEDIUM
      impact: HIGH
      likelihood: MEDIUM
      cwe: "CWE-798: Use of Hard-coded Credentials"
      explicacion: >-
        Nombres de secreto en español e inglés (comun_seguridad.RE_SECRETO), salvo los que dicen que guardan una
        etiqueta (CAMPO_, CABECERA_, TIPO_…); valores con forma de secreto (no una palabra, una cabecera ni un
        esquema). por_defecto.py añade una medida de entropía que semgrep no puede hacer.
    patterns:
      - pattern-either:
          - pattern: $K = "$V"
          - pattern: $F(..., $K="$V", ...)
          - pattern: '{{..., "$K": "$V", ...}}'
      - pattern-not-inside: |
          class $C(..., BaseSettings, ...):
              ...
      - metavariable-regex:
          metavariable: $K
          regex: {q(regex_nombre_secreto())}
      - metavariable-regex:
          metavariable: $V
          regex: {q(regex_valor_secreto())}
"""


def regla_secreto_reserva() -> str:
    return CABECERA + f"""rules:
  - id: secreto-con-valor-de-reserva
    languages: [python]
    severity: ERROR
    message: >-
      El secreto «$K» tiene un valor de reserva escrito en el código. Si la variable no está puesta en el servidor,
      la aplicación ARRANCA con ese valor (que está en el repositorio) en vez de fallar. Mejor os.environ["$K"]: sin
      la variable, la aplicación no arranca.
    metadata:
      categoria: C6
      familia: por_defecto
      category: security
      confidence: HIGH
      impact: HIGH
      likelihood: MEDIUM
      cwe: "CWE-1188: Initialization of a Resource with an Insecure Default"
      explicacion: >-
        La pregunta que decide no es si hay un literal, sino si la aplicación corre con él: getenv(X, "dev") corre;
        environ[X] falla al arrancar. Idea de Trail of Bits (insecure-defaults), escrita con nuestras palabras.
    patterns:
      - pattern-either:
          - pattern: os.getenv("$K", "$V")
          - pattern: os.environ.get("$K", "$V")
          - pattern: os.getenv("$K", default="$V")
          - pattern: os.environ.get("$K", default="$V")
          - pattern: os.environ.setdefault("$K", "$V")
          - pattern: os.getenv("$K") or "$V"
          - pattern: os.environ.get("$K") or "$V"
          - pattern: $CFG.get("$K", "$V")
      - metavariable-regex:
          metavariable: $K
          regex: {q(regex_nombre_secreto())}
      - metavariable-regex:
          metavariable: $V
          regex: '(?i)^(?!(false|true|0|1|no|yes|on|off|n|y)$).+$'
"""


def regla_control() -> str:
    C, D = cs.RE_CONTROL, cs.RE_DESACTIVA
    return CABECERA + f"""rules:
  - id: control-que-falla-abierto
    languages: [python]
    severity: ERROR
    message: >-
      El control de seguridad «$K» queda APAGADO si la variable no está puesta (valor por defecto «$V»). Un
      despliegue que olvide la variable no protege nada y nadie lo nota. Mejor que el valor por defecto sea el
      seguro, o que la aplicación no arranque sin la variable.
    metadata:
      categoria: C6
      familia: por_defecto
      category: security
      confidence: MEDIUM
      impact: HIGH
      likelihood: MEDIUM
      cwe: "CWE-636: Not Failing Securely ('Failing Open')"
    pattern-either:
      - patterns:
          - pattern-either:
              - pattern: os.getenv("$K", "$V")
              - pattern: os.environ.get("$K", "$V")
              - pattern: $CFG.get("$K", "$V")
          - metavariable-regex:
              metavariable: $K
              regex: {q('(?i)^(?!.*' + D + ').*' + C + '.*$')}
          - metavariable-regex:
              metavariable: $V
              regex: (?i)^(false|0|no|off|n|)$
      - patterns:
          - pattern-either:
              - pattern: os.getenv("$K", "$V")
              - pattern: os.environ.get("$K", "$V")
              - pattern: $CFG.get("$K", "$V")
          - metavariable-regex:
              metavariable: $K
              regex: {q('(?i).*' + D + '.*')}
          - metavariable-regex:
              metavariable: $V
              regex: (?i)^(true|1|yes|on|y)$
"""


def regla_control_excepcion() -> str:
    patrones = []
    for exc in ("except Exception:", "except Exception as $E:", "except BaseException:", "except:"):
        patrones.append(f"""          - pattern: |
              try:
                  ...
              {exc}
                  ...
                  return True""")
    for exc in ("except:", "except Exception:"):
        patrones.append(f"""          - pattern: |
              try:
                  ...
              {exc}
                  pass
              return True""")
    return CABECERA + f"""rules:
  - id: control-que-falla-abierto-en-excepcion
    languages: [python]
    severity: ERROR
    message: >-
      «$FN» decide si algo se permite, y si salta una excepción deja pasar (devuelve True). Alguien que provoque un
      error en la comprobación consigue el acceso. En el except, niega: devuelve False, aborta con 401/403 o deja
      que el error suba.
    metadata:
      categoria: C6
      familia: por_defecto
      category: security
      confidence: MEDIUM
      impact: HIGH
      likelihood: MEDIUM
      cwe: "CWE-636: Not Failing Securely ('Failing Open')"
    patterns:
      - pattern-inside: |
          def $FN(...):
              ...
      - metavariable-regex:
          metavariable: $FN
          regex: {q('(?i)' + cs.RE_FUNCION_CONTROL)}
      - pattern-either:
""" + "\n".join(patrones) + "\n"


def todas() -> dict[str, str]:
    out = {f"{i}.yaml": regla_taint(i, fam) for i, fam in cs.SUMIDEROS.items()}
    out["secreto-escrito-en-el-codigo.yaml"] = regla_secreto_escrito()
    out["secreto-con-valor-de-reserva.yaml"] = regla_secreto_reserva()
    out["control-que-falla-abierto.yaml"] = regla_control()
    out["control-que-falla-abierto-en-excepcion.yaml"] = regla_control_excepcion()
    return out


def comprobar() -> list[str]:
    return [n for n, texto in todas().items()
            if not (REGLAS / n).exists() or (REGLAS / n).read_text(encoding="utf-8") != texto]


def autoprueba() -> int:
    fallos = []
    if comprobar():
        fallos.append(f"las reglas de reglas/ no son las que salen de la tabla: {comprobar()}")
    guardada = copy.deepcopy(cs.SUMIDEROS)
    try:
        cs.SUMIDEROS["orden-de-shell"]["llamadas"].append("os.execlp")
        if "os.execlp($X, ...)" not in todas()["orden-de-shell.yaml"]:
            fallos.append("un sumidero añadido a la tabla no llega a la regla de semgrep")
        if "orden-de-shell.yaml" not in comprobar():
            fallos.append("--comprobar no ve que la tabla cambió (rompe)")
    finally:
        cs.SUMIDEROS.clear()
        cs.SUMIDEROS.update(guardada)
    if "(^|_)(" not in regla_secreto_escrito() or "cabecera" not in regla_secreto_escrito():
        fallos.append("la regla de secretos no lleva los segmentos de etiqueta")
    for f in fallos:
        print(f"  ✗ {f}")
    print("autoprueba de generar_reglas.py:", "BIEN" if not fallos else f"MAL ({len(fallos)} fallos)")
    return 0 if not fallos else 4


def main(argv=None) -> int:
    for flujo_ in (sys.stdout, sys.stderr):
        try:
            flujo_.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--comprobar", action="store_true")
    ap.add_argument("--autoprueba", action="store_true")
    a = ap.parse_args(argv)
    if a.autoprueba:
        return autoprueba()
    if a.comprobar:
        malas = comprobar()
        for m in malas:
            print(f"DESFASADA: reglas/{m}")
        print("Al día: las reglas salen de la tabla." if not malas else f"{len(malas)} reglas desfasadas.")
        return 1 if malas else 0
    for nombre, texto in todas().items():
        (REGLAS / nombre).write_text(texto, encoding="utf-8", newline="\n")
        print(f"  reglas/{nombre}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
