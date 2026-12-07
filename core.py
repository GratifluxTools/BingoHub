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
SESSION_FILE = DATA_DIR / "session.json"
SOUND_DIR = DATA_DIR / "sounds"

DEFAULT_COLORS = {
    "bg": "#101820", "fg": "#FFFFFF", "accent": "#FFD23F",
    "drawn": "#E63946", "undrawn": "#2B3A4A",
}
PRESETS = {
    "ダーク": dict(DEFAULT_COLORS),
    "ライト": {"bg": "#F4F6FA", "fg": "#14213D", "accent": "#D62828", "drawn": "#E63946", "undrawn": "#D5DCE6"},
    "配信用グリーンバック": {"bg": "#00FF00", "fg": "#FFFFFF", "accent": "#FFD23F", "drawn": "#E63946", "undrawn": "#2B3A4A"},
}
OUTPUT_SIZES = {
    "1920x1080": "フルHD 1920×1080", "1280x720": "HD 1280×720", "2560x1440": "WQHD 2560×1440",
    "3840x2160": "4K 3840×2160", "1080x1920": "縦型 1080×1920",
}
SOURCE_LABELS = {"auto": "自動抽選", "manual": "手動入力", "preload": "途中登録"}
BINGO_LETTERS = "BINGO"  # 1〜75 を 15 個ずつ B・I・N・G・O に割り当てる
HEX_RE = re.compile(r"#[0-9A-Fa-f]{6}")


def parse_numbers(text: str) -> list[int]:
    """「1, 2、３ 4」のような入力を整数リストにする（全角数字・読点に対応）。"""
    text = unicodedata.normalize("NFKC", text or "")
    return [int(t) for t in re.split(r"[,\s、]+", text) if t.isdigit()]


def size_tuple(key: str) -> list[int]:
    w, h = key.split("x")
    return [int(w), int(h)]


def valid_color(value) -> bool:
    return isinstance(value, str) and HEX_RE.fullmatch(value) is not None


def letters_active(settings: "Settings", low: int, high: int, view: str) -> bool:
    """B-I-N-G-O 表示は「全番号表」かつ 1〜75 のときだけ有効。"""
    return bool(settings.bingo_letters) and view == "board" and low == 1 and high == 75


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
    transparent: bool = False  # OBS 出力の背景を透過する（クロマキー不要）
    bingo_letters: bool = False  # 全番号表を B-I-N-G-O 表示にする（1〜75 のみ）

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
        merged = {**DEFAULT_COLORS, **(s.colors if isinstance(s.colors, dict) else {})}
        s.colors = {k: (v if valid_color(v) else DEFAULT_COLORS[k]) for k, v in merged.items()}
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

    def restore(self, drawn: list[int], sources: list[str]) -> int:
        """保存されていた抽選履歴を復元する。範囲外・重複は捨てる。復元できた件数を返す。"""
        return sum(1 for n, s in zip(drawn, sources) if s in SOURCE_LABELS and self.accept(n, s))

    def trim_to_range(self) -> None:
        """範囲変更後に、範囲外の番号を drawn と sources のペアを崩さずに取り除く。"""
        pairs = [(n, s) for n, s in zip(self.drawn, self.sources) if self.in_range(n)]
        self.drawn = [n for n, _ in pairs]
        self.sources = [s for _, s in pairs]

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
            "transparent": layout.get("transparent", False),
            "letters": layout.get("letters", False),
        }


# ---- 抽選履歴の自動保存（クラッシュ・誤終了からの復帰用） ------------------
def save_session(game: Bingo) -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = SESSION_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"drawn": game.drawn, "sources": game.sources}), encoding="utf-8")
        tmp.replace(SESSION_FILE)  # 途中で落ちても古いファイルが壊れないよう置き換える
    except OSError:
        pass  # 保存できなくても抽選は続ける


def load_session() -> dict | None:
    try:
        data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    drawn, sources = data.get("drawn"), data.get("sources")
    if not isinstance(drawn, list) or not isinstance(sources, list) or len(drawn) != len(sources):
        return None
    return {"drawn": drawn, "sources": sources}


def clear_session() -> None:
    try:
        SESSION_FILE.unlink()
    except OSError:
        pass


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
# 単位 --u はステージの高さ1%。横長は左に大きい番号、縦長（w < h）は上下に積む。
PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;overflow:hidden}
#stage{position:absolute;left:50%;top:50%;box-sizing:border-box;display:grid;
  grid-template-columns:34% 1fr;grid-template-rows:1fr auto;gap:calc(var(--u)*2);
  padding:calc(var(--u)*3);font-family:sans-serif;transform-origin:center}
#big{grid-column:1;grid-row:1;display:flex;align-items:center;justify-content:center;
  font-weight:900;line-height:1;font-size:calc(var(--u)*40);min-width:0;overflow:hidden}
#recent{grid-column:1;grid-row:2;display:flex;flex-wrap:wrap;align-content:flex-start;gap:calc(var(--u)*1.5)}
#board{grid-column:2;grid-row:1;display:grid;align-content:center;min-width:0;min-height:0;
  grid-template-columns:repeat(auto-fill,minmax(calc(var(--u)*8),1fr));gap:calc(var(--u)*1)}
#board.lettered{display:flex;justify-content:space-around;align-items:center}
#foot{grid-column:2;grid-row:2;text-align:right;font-size:calc(var(--u)*3);opacity:.9}
.b{display:flex;align-items:center;justify-content:center;border-radius:50%;aspect-ratio:1;
  font-weight:700;font-size:calc(var(--u)*3.4)}
.col{display:flex;flex-direction:column;align-items:center;gap:calc(var(--u)*0.6)}
.lt{font-weight:900;font-size:calc(var(--u)*4.5);line-height:1}
.lb{width:calc(var(--u)*4.2);height:calc(var(--u)*4.2);font-size:calc(var(--u)*2.2)}
.r{width:calc(var(--u)*9);height:calc(var(--u)*9);border-radius:50%;display:flex;align-items:center;
  justify-content:center;font-weight:700;font-size:calc(var(--u)*3.6)}
#stage.portrait{grid-template-columns:1fr;grid-template-rows:auto auto 1fr auto}
#stage.portrait #big{grid-column:1;grid-row:1;font-size:calc(var(--u)*30)}
#stage.portrait #recent{grid-column:1;grid-row:2}
#stage.portrait #board{grid-column:1;grid-row:3;grid-template-columns:repeat(auto-fill,minmax(calc(var(--u)*5),1fr))}
#stage.portrait #board.lettered{grid-template-columns:none}
#stage.portrait #foot{grid-column:1;grid-row:4}
#stage.portrait .r{width:calc(var(--u)*6);height:calc(var(--u)*6);font-size:calc(var(--u)*2.4)}
#stage.portrait .b{font-size:calc(var(--u)*2.2)}
#stage.portrait .lt{font-size:calc(var(--u)*3)}
#stage.portrait .lb{width:calc(var(--u)*2.8);height:calc(var(--u)*2.8);font-size:calc(var(--u)*1.4)}
</style></head><body><div id="stage"><div id="big">--</div><div id="recent"></div>
<div id="board"></div><div id="foot"></div></div>
<script>
const SRC={auto:'自動抽選',manual:'手動入力',preload:'途中登録'};
const LETTERS='BINGO';
const st=document.getElementById('stage');
const bigEl=document.getElementById('big');
const recentEl=document.getElementById('recent');
const boardEl=document.getElementById('board');
const footEl=document.getElementById('foot');
let S=null, rollId=null, rolling=false, timer=null;
function pad(v){return String(v).padStart(2,'0');}
function clock(d){return d.getFullYear()+'/'+pad(d.getMonth()+1)+'/'+pad(d.getDate())+' '+pad(d.getHours())+':'+pad(d.getMinutes())+':'+pad(d.getSeconds());}
function ball(x,c,on,cls){return '<div class="'+(cls||'b')+'" style="background:'+(on?c.drawn:c.undrawn)+';color:'+c.fg+'">'+x+'</div>';}
function foot(){
  if(!S) return;
  const parts=[];
  if(S.footer.source){ parts.push(rolling?'抽選中…':(S.last_source?'直近：'+SRC[S.last_source]:'')); }
  if(S.footer.time){ parts.push(clock(new Date())); }
  footEl.textContent=parts.filter(Boolean).join('　');
}
function fit(s){
  const w=s.size[0], h=s.size[1];
  st.style.width=w+'px'; st.style.height=h+'px';
  st.style.setProperty('--u',(h/100)+'px');
  st.classList.toggle('portrait', w<h);
  st.style.transform='translate(-50%,-50%) scale('+Math.min(innerWidth/w,innerHeight/h)+')';
}
function render(s){
  const c=s.colors, tr=!!s.transparent;
  const bg=tr?'transparent':c.bg;
  document.documentElement.style.background=bg;
  document.body.style.background=bg;
  st.style.background=bg; st.style.color=c.fg;
  fit(s);
  const prev=s.drawn.slice(0,-1);                 // 今出た番号を除いた既出
  const shown=rolling?prev:s.drawn;               // 演出中は今の番号をまだ表に入れない
  if(!rolling) bigEl.textContent=(s.last===null?'--':s.last);
  bigEl.style.color=c.accent;
  recentEl.innerHTML=prev.slice(-5).reverse()
    .map(x=>'<div class="r" style="background:'+c.drawn+';color:'+c.fg+'">'+x+'</div>').join('');
  const on=new Set(shown);
  if(s.view==='drawn'){
    boardEl.className='';
    boardEl.innerHTML=[...shown].sort((x,y)=>x-y).map(x=>ball(x,c,true)).join('');
  } else if(s.letters){
    let h='';
    for(let i=0;i<5;i++){
      h+='<div class="col"><div class="lt" style="color:'+c.accent+'">'+LETTERS[i]+'</div>';
      for(let x=i*15+1;x<=i*15+15;x++) h+=ball(x,c,on.has(x),'b lb');
      h+='</div>';
    }
    boardEl.className='lettered'; boardEl.innerHTML=h;
  } else {
    let b='';
    for(let x=s.low;x<=s.high;x++) b+=ball(x,c,on.has(x));
    boardEl.className=''; boardEl.innerHTML=b;
  }
  foot();
}
function startRoll(s){
  rolling=true; clearInterval(timer);
  const dur=s.roll_seconds*1000, t0=Date.now();
  const prev=new Set(s.drawn.slice(0,-1)), pool=[];
  for(let x=s.low;x<=s.high;x++) if(!prev.has(x)) pool.push(x);
  timer=setInterval(()=>{
    if(Date.now()-t0>=dur){clearInterval(timer); rolling=false; render(S); return;}
    if(pool.length) bigEl.textContent=pool[Math.floor(Math.random()*pool.length)];
  },70);
}
function onState(s){
  if(!s || !s.size) return;
  if(rollId===null){ rollId=s.roll_id; }
  else if(s.roll_id!==rollId){ rollId=s.roll_id; if(s.roll_seconds>0){ S=s; startRoll(s); } }
  S=s; render(s);
}
// 状態はサーバーから Server-Sent Events で届く（変化があった時だけ即時に来る）
const es=new EventSource('/events');
es.onmessage=e=>{ try{ onState(JSON.parse(e.data)); }catch(_){} };
fetch('/state',{cache:'no-store'}).then(r=>r.json()).then(onState).catch(()=>{});
window.addEventListener('resize',()=>{ if(S) fit(S); });
setInterval(foot,250);
</script></body></html>"""


class DisplayServer:
    """127.0.0.1 で小さな Web サーバーを立て、OBS のブラウザソースから表示できるようにする。"""

    def __init__(self):
        self.state: dict = {}
        self._httpd = None
        self._gen = None  # 起動ごとの識別子。停止するとSSE接続のループが抜ける
        self._version = 0
        self._cond = threading.Condition()

    def update(self, state: dict) -> None:
        with self._cond:
            self.state = state
            self._version += 1
            self._cond.notify_all()

    @property
    def running(self) -> bool:
        return self._httpd is not None

    def start(self, port: int) -> None:
        """指定ポートで起動する。ポートが使えない場合は OSError を投げる。"""
        self.stop()
        outer = self
        gen = object()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/events"):
                    self._stream()
                    return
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

            def _stream(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                seen = -1
                try:
                    while outer._gen is gen:
                        with outer._cond:
                            outer._cond.wait_for(lambda: outer._version != seen or outer._gen is not gen,
                                                 timeout=5)
                            seen = outer._version
                            payload = json.dumps(outer.state, ensure_ascii=False)
                        if outer._gen is not gen:
                            break
                        self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                        self.wfile.flush()
                except OSError:
                    pass  # OBS 側が閉じた・再接続した

            def log_message(self, *args):
                pass

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)  # ここで失敗すると OSError
        self._httpd = httpd
        self._gen = gen
        threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def stop(self) -> None:
        with self._cond:
            self._gen = None
            self._cond.notify_all()
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
