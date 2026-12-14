"""HTTP keyboard and mouse control for the active X11 desktop."""

import argparse
import ctypes as C
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer


def bind(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


class Desktop:
    def __init__(self):
        x11 = C.CDLL("libX11.so.6")
        xtst = C.CDLL("libXtst.so.6")
        pointer, integer, unsigned = C.c_void_p, C.c_int, C.c_uint
        self.display = bind(x11, "XOpenDisplay", pointer, C.c_char_p)(None)
        if not self.display:
            raise RuntimeError("Cannot open DISPLAY. Start from the logged-in X11 desktop.")
        self.close = bind(x11, "XCloseDisplay", integer, pointer)
        query = bind(xtst, "XTestQueryExtension", integer, pointer,
                     *([C.POINTER(integer)] * 4))
        if not query(self.display, *(C.byref(integer()) for _ in range(4))):
            raise RuntimeError("The X11 server does not support XTEST.")
        self.screen = bind(x11, "XDefaultScreen", integer, pointer)(self.display)
        self.width = bind(x11, "XDisplayWidth", integer, pointer, integer)
        self.height = bind(x11, "XDisplayHeight", integer, pointer, integer)
        self.keysym = bind(x11, "XStringToKeysym", C.c_ulong, C.c_char_p)
        self.keycode = bind(x11, "XKeysymToKeycode", C.c_ubyte, pointer, C.c_ulong)
        self.mapping = bind(x11, "XGetKeyboardMapping", C.POINTER(C.c_ulong),
                            pointer, C.c_ubyte, integer, C.POINTER(integer))
        self.free = bind(x11, "XFree", integer, pointer)
        self.key = bind(xtst, "XTestFakeKeyEvent", integer, pointer, unsigned,
                        integer, C.c_ulong)
        self.button = bind(xtst, "XTestFakeButtonEvent", integer, pointer, unsigned,
                           integer, C.c_ulong)
        self.move = bind(xtst, "XTestFakeMotionEvent", integer, pointer, integer,
                         integer, integer, C.c_ulong)
        self.sync = bind(x11, "XSync", integer, pointer, integer)

    def dimensions(self):
        return self.width(self.display, self.screen), self.height(self.display, self.screen)

    def resolve_key(self, name):
        if type(name) is not str or not name.isascii() or not 1 <= len(name) <= 64:
            raise ValueError("Each key must be an ASCII X11 keysym name.")
        symbol = self.keysym(name.encode("ascii"))
        code = self.keycode(self.display, symbol) if symbol else 0
        if not code:
            raise ValueError(f"Key is unavailable in the current keyboard map: {name}")
        count = C.c_int()
        mapping = self.mapping(self.display, code, 1, C.byref(count))
        if not mapping:
            raise RuntimeError("Could not read the X11 keyboard map.")
        try:
            if count.value < 1 or mapping[0] != symbol:
                raise ValueError(f"Use a base key and explicit modifiers for: {name}")
        finally:
            self.free(mapping)
        return code

    def act(self, path, data):
        if path == "/v1/keyboard/press":
            names = data.get("keys")
            if set(data) != {"keys"} or type(names) is not list or not 1 <= len(names) <= 8:
                raise ValueError("Provide keys as an array of one to eight X11 key names.")
            codes = [self.resolve_key(name) for name in names]
            if len(set(codes)) != len(codes):
                raise ValueError("Keys must not repeat in a chord.")
            self.pulse(self.key, codes)
        elif path == "/v1/mouse/move":
            width, height = self.dimensions()
            x, y = data.get("x"), data.get("y")
            if (set(data) != {"x", "y"} or type(x) is not int or type(y) is not int
                    or not (0 <= x < width and 0 <= y < height)):
                raise ValueError(f"Provide integer x and y within the {width}x{height} desktop.")
            self.inject(self.move, self.screen, x, y)
        elif path == "/v1/mouse/click":
            button, count = data.get("button"), data.get("count", 1)
            buttons = {"left": 1, "middle": 2, "right": 3}
            if (set(data) - {"button", "count"} or type(button) is not str
                    or button not in buttons or type(count) is not int or count not in (1, 2)):
                raise ValueError("Provide button as left, middle or right and optional count 1 or 2.")
            for _ in range(count):
                self.pulse(self.button, [buttons[button]])
        elif path == "/v1/mouse/scroll":
            steps = data.get("steps")
            if set(data) != {"steps"} or type(steps) is not int or not 1 <= abs(steps) <= 20:
                raise ValueError("Provide nonzero integer steps between -20 and 20.")
            for _ in range(abs(steps)):
                self.pulse(self.button, [4 if steps > 0 else 5])
        self.sync(self.display, 0)

    def inject(self, event, *args):
        if not event(self.display, *args, 0):
            raise RuntimeError("Could not send X11 input.")

    def pulse(self, event, codes):
        pressed = []
        try:
            for code in codes:
                self.inject(event, code, 1)
                pressed.append(code)
        finally:
            for code in reversed(pressed):
                event(self.display, code, 0, 0)
            self.sync(self.display, 0)


class Handler(BaseHTTPRequestHandler):
    actions = {"/v1/keyboard/press", "/v1/mouse/move", "/v1/mouse/click", "/v1/mouse/scroll"}

    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def reply(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        header = self.headers.get("Authorization", "").encode("latin-1")
        if hmac.compare_digest(header, self.server.authorization):
            return True
        self.reply(401, {"error": "Bearer token required."})
        return False

    def do_GET(self):
        if not self.authorized():
            return
        if self.path != "/v1/screen":
            self.reply(404, {"error": "Unknown endpoint."})
            return
        width, height = self.server.desktop.dimensions()
        self.reply(200, {"width": width, "height": height})

    def do_POST(self):
        if not self.authorized():
            return
        if self.path not in self.actions:
            self.reply(404, {"error": "Unknown endpoint."})
            return
        if self.headers.get_content_type() != "application/json":
            self.reply(415, {"error": "Use application/json."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= 4096:
                raise ValueError("Content-Length must be between 1 and 4096.")
            try:
                data = json.loads(self.rfile.read(size).decode("utf-8"))
            except (ValueError, RecursionError) as error:
                raise ValueError("Invalid UTF-8 JSON.") from error
            if type(data) is not dict:
                raise ValueError("Provide a JSON object.")
            self.server.desktop.act(self.path, data)
        except ValueError as error:
            self.reply(400, {"error": str(error)})
        except RuntimeError as error:
            self.reply(500, {"error": str(error)})
        else:
            self.reply(200, {"ok": True})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535.")
    token = os.environ.get("CONTROLLER_API_TOKEN", "")
    if len(token) < 32 or any(not 33 <= ord(char) <= 126 for char in token):
        parser.error("Set CONTROLLER_API_TOKEN to at least 32 printable ASCII characters without spaces.")
    desktop = Desktop()
    try:
        with HTTPServer(("127.0.0.1", args.port), Handler) as server:
            server.authorization = f"Bearer {token}".encode("ascii")
            server.desktop = desktop
            print(f"Listening on http://127.0.0.1:{args.port}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    finally:
        desktop.close(desktop.display)


if __name__ == "__main__":
    main()
