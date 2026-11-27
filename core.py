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
OUTPUT_SIZES = {
    "1920x1080": "フルHD 1920×1080", "1280x720": "HD 1280×720", "2560x1440": "WQHD 2560×1440",
    "3840x2160": "4K 3840×2160", "1080x1920": "縦型 1080×1920",
}
SOURCE_LABELS = {"auto": "自動抽選", "manual": "手動入力", "preload": "途中登録"}


def parse_numbers(text: str) -> list[int]:
    """「1, 2、３ 4」のような入力を整数リストにする（全角数字・読点に対応）。"""
    text = unicodedata.normalize("NFKC", text or "")
    return [int(t) for t in re.split(r"[,\s、]+", text) if t.isdigit()]


def size_tuple(key: str) -> list[int]:
    w, h = key.split("x")
    return [int(w), int(h)]


@dataclass
class Settings:
    low: int = 1
    high: int = 75
    colors: dict = field(default_factory=lambda: dict(DEFAULT_COLORS))
    sounds: dict = field(default_factory=dict)  # {"draw": "/path/to.wav"} 未設定なら既定音
    server_port: int = 8765
    server_on: bool = False
    test_sequence: str = ""  # 動作確認用の出目（カンマ区切り）。本番では空欄
    roll_seconds: float = 3.0  # 抽選演出の秒数（0で演出なし）
    out_size: str = "1920x1080"
    footer_source: bool = True
    footer_time: bool = True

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
        if s.out_size not in OUTPUT_SIZES:
            s.out_size = "1920x1080"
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
        self.sources: list[str] = []  # drawn と同じ順で "auto" / "manual" / "preload"
        self.sequence: list[int] = []  # 動作確認用の出目キュー
        self.roll_id = 0  # 新しい番号が出るたびに増える（OBS側の演出トリガー）
        self.roll_seconds = 0.0

    def in_range(self, n: int) -> bool:
        return self.low <= n <= self.high

    def pool(self) -> list[int]:
        return [n for n in range(self.low, self.high + 1) if n not in self.drawn]

    def accept(self, n: int, source: str = "manual") -> bool:
        """番号を記録する。範囲外・出済みなら False。"""
        if self.in_range(n) and n not in self.drawn:
            self.drawn.append(n)
            self.sources.append(source)
            return True
        return False

    def preload(self, numbers: list[int]) -> int:
        """途中から開始：既に出ている番号をまとめて登録。登録できた件数を返す。"""
        return sum(1 for n in numbers if self.accept(n, "preload"))

    def draw(self) -> int | None:
        """抽選。動作確認用の出目キューがあればそれを優先し、なければランダム。"""
        while self.sequence:
            n = self.sequence.pop(0)
            if self.accept(n, "auto"):
                return n
        pool = self.pool()
        if not pool:
            return None
        n = random.choice(pool)
        self.drawn.append(n)
        self.sources.append("auto")
        return n

    def undo(self) -> int | None:
        if not self.drawn:
            return None
        self.sources.pop()
        return self.drawn.pop()

    def reset(self) -> None:
        self.drawn.clear()
        self.sources.clear()

    def state(self, colors: dict, view: str, layout: dict) -> dict:
        return {
            "last": self.drawn[-1] if self.drawn else None,
            "last_source": self.sources[-1] if self.sources else None,
            "drawn": list(self.drawn),
            "low": self.low, "high": self.high,
            "view": view, "colors": colors,
            "roll_id": self.roll_id, "roll_seconds": self.roll_seconds,
            "size": layout["size"], "footer": layout["footer"],
        }


# ---- 効果音 -------------------------------------------------------------
def _write_chime(path: Path, freqs: list[float], dur: float, rate: int = 22050) -> None:
    frames = bytearray()
    seg = int(rate * dur)
    for f in freqs:
        for i in range(seg):
            env = math.exp(-4 * i / seg)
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
    """効果音を再生する。Windows は winsound、Linux は aplay/paplay（wav 専用）。"""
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
# 画面は指定サイズの「ステージ」を作り、ブラウザ幅に合わせて縮小表示する。
# 単位 --u はステージの高さ1%。OBSのブラウザソースはこの出力サイズに合わせて設定する。
PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;overflow:hidden}
#stage{position:absolute;left:50%;top:50%;box-sizing:border-box;display:grid;
  grid-template-columns:34% 1fr;grid-template-rows:1fr auto;gap:calc(var(--u)*2);
  padding:calc(var(--u)*3);font-family:sans-serif;transform-origin:center}
#big{grid-column:1;grid-row:1;display:flex;align-items:center;justify-content:center;
  font-weight:900;line-height:1;font-size:calc(var(--u)*40);min-width:0;overflow:hidden}
#recent{grid-column:1;grid-row:2;display:flex;flex-wrap:wrap;align-content:flex-start;gap:calc(var(--u)*1.5)}
#board{grid-column:2;grid-row:1;display:grid;align-content:center;
  grid-template-columns:repeat(auto-fill,minmax(calc(var(--u)*8),1fr));gap:calc(var(--u)*1)}
#foot{grid-column:2;grid-row:2;text-align:right;font-size:calc(var(--u)*3);opacity:.9}
.b{display:flex;align-items:center;justify-content:center;border-radius:50%;aspect-ratio:1;
  font-weight:700;font-size:calc(var(--u)*3.4)}
.r{width:calc(var(--u)*9);height:calc(var(--u)*9);border-radius:50%;display:flex;align-items:center;
  justify-content:center;font-weight:700;font-size:calc(var(--u)*3.6)}
</style></head><body><div id="stage"><div id="big">--</div><div id="recent"></div>
<div id="board"></div><div id="foot"></div></div>
<script>
const SRC={auto:'自動抽選',manual:'手動入力',preload:'途中登録'};
const st=document.getElementById('stage');
let S=null, rollId=null, rolling=false, timer=null;
function pad(v){return String(v).padStart(2,'0');}
function clock(d){return d.getFullYear()+'/'+pad(d.getMonth()+1)+'/'+pad(d.getDate())+' '+pad(d.getHours())+':'+pad(d.getMinutes())+':'+pad(d.getSeconds());}
function ball(x,c,on){return '<div class="b" style="background:'+(on?c.drawn:c.undrawn)+';color:'+c.fg+'">'+x+'</div>';}
function foot(){
  if(!S) return;
  const parts=[];
  if(S.footer.source){ parts.push(rolling?'抽選中…':(S.last_source?'直近：'+SRC[S.last_source]:'')); }
  if(S.footer.time){ parts.push(clock(new Date())); }
  document.getElementById('foot').textContent=parts.filter(Boolean).join('　');
}
function fit(s){
  const w=s.size[0], h=s.size[1];
  st.style.width=w+'px'; st.style.height=h+'px';
  st.style.setProperty('--u',(h/100)+'px');
  st.style.transform='translate(-50%,-50%) scale('+Math.min(innerWidth/w,innerHeight/h)+')';
}
function render(s){
  const c=s.colors;
  document.body.style.background=c.bg;
  st.style.background=c.bg; st.style.color=c.fg;
  fit(s);
  const prev=s.drawn.slice(0,-1);                 // 今出た番号を除いた既出
  const shown=rolling?prev:s.drawn;               // 演出中は今の番号をまだ表に入れない
  const big=document.getElementById('big');
  if(!rolling) big.textContent=(s.last===null?'--':s.last);
  big.style.color=c.accent;
  document.getElementById('recent').innerHTML=prev.slice(-5).reverse()
    .map(x=>'<div class="r" style="background:'+c.drawn+';color:'+c.fg+'">'+x+'</div>').join('');
  const on=new Set(shown); let b='';
  if(s.view==='drawn'){[...shown].sort((x,y)=>x-y).forEach(x=>b+=ball(x,c,true));}
  else{for(let x=s.low;x<=s.high;x++) b+=ball(x,c,on.has(x));}
  document.getElementById('board').innerHTML=b;
  foot();
}
function startRoll(s){
  rolling=true; clearInterval(timer);
  const dur=s.roll_seconds*1000, t0=Date.now();
  const prev=new Set(s.drawn.slice(0,-1)), pool=[];
  for(let x=s.low;x<=s.high;x++) if(!prev.has(x)) pool.push(x);
  const big=document.getElementById('big');
  timer=setInterval(()=>{
    if(Date.now()-t0>=dur){clearInterval(timer); rolling=false; render(S); return;}
    if(pool.length) big.textContent=pool[Math.floor(Math.random()*pool.length)];
  },70);
}
async function tick(){
  try{
    const s=await (await fetch('/state',{cache:'no-store'})).json();
    if(rollId===null){ rollId=s.roll_id; }
    else if(s.roll_id!==rollId){ rollId=s.roll_id; if(s.roll_seconds>0){ S=s; startRoll(s); } }
    S=s; render(s);
  }catch(e){}
}
setInterval(tick,300); setInterval(foot,250); tick();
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

            def log_message(self, *args):
                pass

        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
