"""ビンゴの状態・設定・効果音・OBS用出力サーバー（UI非依存）。"""
import http.server
import json
import math
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import threading
import unicodedata
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path

DATA_DIR = Path(os.environ.get("BINGOHUB_DATA", Path.home() / ".bingohub"))
SETTINGS_FILE = DATA_DIR / "settings.json"
SOUND_DIR = DATA_DIR / "sounds"

DEFAULT_COLORS = {
    "bg": "#101820", "fg": "#FFFFFF", "accent": "#FFD23F",
    "drawn": "#E63946", "undrawn": "#2B3A4A",
}


def parse_numbers(text: str) -> list[int]:
    """「1, 2、３ 4」のような入力を整数リストにする（全角数字・読点に対応）。"""
    text = unicodedata.normalize("NFKC", text or "")
    return [int(t) for t in re.split(r"[,\s、]+", text) if t.isdigit()]


@dataclass
class Settings:
    low: int = 1
    high: int = 75
    colors: dict = field(default_factory=lambda: dict(DEFAULT_COLORS))
    sounds: dict = field(default_factory=dict)  # {"draw": "/path/to/file"} 未設定なら既定音
    server_port: int = 8765
    server_on: bool = False
    test_sequence: str = ""  # 動作確認用の出目（カンマ区切り）。本番では空欄

    @classmethod
    def load(cls) -> "Settings":
        s = cls()
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            for k, v in data.items():
                if hasattr(s, k):
                    setattr(s, k, v)
        except (OSError, ValueError):
            pass
        s.colors = {**DEFAULT_COLORS, **s.colors}
        return s

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")


class Bingo:
    def __init__(self, low: int = 1, high: int = 75):
        if low >= high:
            raise ValueError("最小値は最大値より小さくしてください")
        self.low, self.high = low, high
        self.drawn: list[int] = []
        self.sequence: list[int] = []  # 動作確認用の出目キュー

    def in_range(self, n: int) -> bool:
        return self.low <= n <= self.high

    def pool(self) -> list[int]:
        return [n for n in range(self.low, self.high + 1) if n not in self.drawn]

    def accept(self, n: int) -> bool:
        """手動で出た番号を記録する。範囲外・出済みなら False。"""
        if self.in_range(n) and n not in self.drawn:
            self.drawn.append(n)
            return True
        return False

    def preload(self, numbers: list[int]) -> int:
        """途中から開始：既に出ている番号をまとめて登録。登録できた件数を返す。"""
        return sum(1 for n in numbers if self.accept(n))

    def draw(self) -> int | None:
        """抽選。動作確認用の出目キューがあればそれを優先し、なければランダム。"""
        while self.sequence:
            n = self.sequence.pop(0)
            if self.accept(n):
                return n
        pool = self.pool()
        if not pool:
            return None
        n = random.choice(pool)
        self.drawn.append(n)
        return n

    def undo(self) -> int | None:
        return self.drawn.pop() if self.drawn else None

    def reset(self) -> None:
        self.drawn.clear()

    def state(self, colors: dict, view: str) -> dict:
        return {
            "last": self.drawn[-1] if self.drawn else None,
            "drawn": list(self.drawn),
            "low": self.low, "high": self.high,
            "view": view, "colors": colors,
        }


# ---- 効果音 -------------------------------------------------------------
def _write_chime(path: Path, freqs: list[float], dur: float, rate: int = 22050) -> None:
    frames = bytearray()
    seg = int(rate * dur)
    for f in freqs:
        for i in range(seg):
            env = math.exp(-4 * i / seg)  # 減衰して自然な音に
            frames += struct.pack("<h", int(12000 * env * math.sin(2 * math.pi * f * i / rate)))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


def ensure_default_sounds() -> None:
    SOUND_DIR.mkdir(parents=True, exist_ok=True)
    if not (SOUND_DIR / "draw.wav").exists():
        _write_chime(SOUND_DIR / "draw.wav", [880, 1320], 0.18)
    if not (SOUND_DIR / "end.wav").exists():
        _write_chime(SOUND_DIR / "end.wav", [660, 495, 330], 0.3)


def sound_path(name: str, settings: Settings) -> Path:
    custom = settings.sounds.get(name)
    if custom and Path(custom).exists():
        return Path(custom)
    return SOUND_DIR / f"{name}.wav"


def play_sound(path: Path) -> None:
    """効果音を再生する。Windows は winsound、Linux は aplay/paplay（標準機能のみ・wav 専用）。"""
    try:
        if sys.platform == "win32":
            import winsound
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
        else:
            exe = shutil.which("paplay") or shutil.which("aplay")
            if exe:
                subprocess.Popen([exe, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass  # 音が鳴らなくても抽選は続ける


# ---- OBS 用出力（ブラウザソース） ---------------------------------------
PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;overflow:hidden}
body{display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:sans-serif}
#n{font-size:38vh;font-weight:900;line-height:1}
#r{font-size:5vh;font-weight:700;margin:1vh 0 2vh}
#h{display:flex;flex-wrap:wrap;gap:.5vh;justify-content:center;width:92%}
.c{width:4.6vh;height:4.6vh;display:flex;align-items:center;justify-content:center;border-radius:.8vh;font-size:2.4vh;font-weight:700}
</style></head><body><div id="n">--</div><div id="r"></div><div id="h"></div>
<script>
function cell(x,c,on){return '<div class="c" style="background:'+(on?c.drawn:c.undrawn)+';color:'+c.fg+'">'+x+'</div>';}
function render(s){
  const c=s.colors;
  document.body.style.background=c.bg; document.body.style.color=c.fg;
  const n=document.getElementById('n');
  n.textContent=(s.last===null?'--':s.last); n.style.color=c.accent;
  document.getElementById('r').textContent=s.drawn.slice(-6,-1).reverse().join('  ');
  const on=new Set(s.drawn); let html='';
  if(s.view==='drawn'){[...s.drawn].sort((a,b)=>a-b).forEach(x=>html+=cell(x,c,true));}
  else{for(let x=s.low;x<=s.high;x++) html+=cell(x,c,on.has(x));}
  document.getElementById('h').innerHTML=html;
}
async function tick(){try{render(await (await fetch('/state',{cache:'no-store'})).json());}catch(e){}}
setInterval(tick,400); tick();
</script></body></html>"""


class DisplayServer:
    """127.0.0.1 で小さな Web サーバーを立て、OBS のブラウザソースから表示できるようにする。"""

    def __init__(self):
        self.state: dict = {}
        self._httpd = None

    def update(self, state: dict) -> None:
        self.state = state

    @property
    def running(self) -> bool:
        return self._httpd is not None

    def start(self, port: int) -> None:
        self.stop()
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/state"):
                    body = json.dumps(outer.state, ensure_ascii=False).encode("utf-8")
                    ctype = "application/json; charset=utf-8"
                else:
                    body = PAGE.encode("utf-8")
                    ctype = "text/html; charset=utf-8"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):  # ログを出さない
                pass

        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
