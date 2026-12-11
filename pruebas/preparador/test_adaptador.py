"""La plantilla del adaptador contra un servidor HTTP mínimo (puerto 9034): sesión con token OAuth2, pedir() sin
seguir redirecciones y con la cabecera del modo. La versión de interfaz no tenía ni token ni pedir(): estas pruebas
solo corren con la nueva."""
import importlib.util
import json
import os
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

PLANTILLA = Path(os.environ.get("PREPARADOR_PLANTILLA") or (Path(os.environ.get("AGENTES_CLAUDE") or Path(__file__).resolve().parents[2] / "claude")) / "skills" /
                 "preparador-codigo" / "plantilla_adaptador" / "adaptador_servidor.py")


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, codigo, datos, extra=None):
        cuerpo = json.dumps(datos).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_POST(self):
        cuerpo = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        if self.path == "/token":
            ok = "username=ana" in cuerpo and "password=prueba" in cuerpo
            return self._json(200 if ok else 400, {"access_token": "tk-ana"} if ok else {"detail": "no"})
        self._json(404, {})

    def do_GET(self):
        if self.path == "/salud":
            return self._json(200, True)
        if self.path == "/yo":
            if self.headers.get("Authorization") == "Bearer tk-ana":
                return self._json(200, {"yo": "ana"})
            return self._json(401, {"detail": "sin token"})
        if self.path == "/viejo":
            return self._json(302, {}, {"Location": "/salud"})
        self._json(404, {})


@pytest.fixture()
def servidor():
    s = ThreadingHTTPServer(("127.0.0.1", 9034), _H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


def _cargar(d):
    shutil.copy(PLANTILLA, d / "adaptador.py")
    (d / "rutas.json").write_text(json.dumps({"yo": "/yo", "yo__anonimo": "/yo", "viejo": "/viejo"}), encoding="utf-8")
    (d / "sesiones.json").write_text(json.dumps({"principal": "ana", "sufijos": {"__anonimo": "anonimo"}, "modos": {
        "ana": [{"token": "/token", "campos": {"username": "ana", "password": "prueba"}, "comprobar": "/yo"}],
        "anonimo": []}}), encoding="utf-8")
    os.environ.update(PROYECTO_PUERTO="9034", REUTILIZAR_SERVIDOR="1", PROYECTO_REGISTROS=str(d / "reg"))
    spec = importlib.util.spec_from_file_location("ad_prueba", d / "adaptador.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.SONDA = "/salud"
    return m


def test_token_y_pedir(servidor, tmp_path):
    ad = _cargar(tmp_path)
    ad.arrancar()
    assert hasattr(ad, "pedir") and hasattr(ad, "sesion"), "la plantilla no ofrece pedir() ni sesion()"
    assert ad.sesion("ana")["cabeceras"]["Authorization"] == "Bearer tk-ana"
    assert ad.pedir("yo")[0] == 200
    assert ad.pedir("yo__anonimo")[0] == 401
    estado, cab, _ = ad.pedir("viejo")
    assert estado == 302 and cab.get("Location") == "/salud"      # no sigue la redirección
    assert [n for n, _ in ad.rutas(["yo*"])] == ["yo", "yo__anonimo"]


def test_token_que_no_entra_corta_con_4(servidor, tmp_path):
    ad = _cargar(tmp_path)
    ad.SESIONES["modos"]["ana"][0]["campos"]["password"] = "mala"
    with pytest.raises(SystemExit) as e:
        ad.arrancar()
    assert e.value.code == 4
