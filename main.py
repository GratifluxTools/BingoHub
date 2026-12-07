"""BingoHub のUI（Flet）。"""
import random
import threading
import time

import flet as ft

from core import (BINGO_LETTERS, DEFAULT_COLORS, OUTPUT_SIZES, PRESETS, Bingo, DisplayServer, Settings,
                  clear_session, ensure_default_sounds, letters_active, load_session, parse_numbers,
                  play_sound, save_session, size_tuple, sound_path, valid_color)

COLOR_LABELS = {"bg": "背景", "fg": "文字", "accent": "大きい番号", "drawn": "出た番号", "undrawn": "未出の番号"}


def main(page: ft.Page):
    page.title = "BingoHub"
    page.padding = 12
    page.theme_mode = ft.ThemeMode.DARK
    page.window.width = 1280
    page.window.height = 860
    page.window.min_width = 900
    page.window.min_height = 640

    settings = Settings.load()
    ensure_default_sounds()
    game = Bingo(settings.low, settings.high)
    game.sequence = parse_numbers(settings.test_sequence)
    server = DisplayServer()
    rolling = {"on": False}
    typing = {"on": False}        # 入力欄にフォーカスがある間はショートカットを無効化
    last_draw = {"t": 0.0}        # 連打・キー二重発火による二重抽選を防ぐ
    saved = load_session()
    session = {"ok": saved is None or not saved["drawn"]}  # 復元するか決めるまで上書き保存しない

    def notify(msg: str) -> None:
        page.snack_bar = ft.SnackBar(content=ft.Text(msg), open=True)
        page.update()

    big = ft.Text("--", size=110, weight=ft.FontWeight.BOLD)
    status = ft.Text("", size=16)
    test_badge = ft.Container(
        content=ft.Row([
            ft.Icon(ft.Icons.WARNING_AMBER, color=ft.Colors.BLACK, size=18),
            ft.Text("動作確認用の出目を使用中（配信前に設定の出目を空欄にしてください）",
                    color=ft.Colors.BLACK, size=12, weight=ft.FontWeight.BOLD),
        ], spacing=6, tight=True),
        bgcolor=ft.Colors.AMBER, padding=ft.padding.symmetric(horizontal=10, vertical=6),
        border_radius=6, visible=False,
    )
    recent = ft.Row(wrap=True, spacing=8, run_spacing=8)
    board = ft.GridView(expand=True, max_extent=76, spacing=6, run_spacing=6, child_aspect_ratio=1.0)
    letter_view = ft.Column(scroll=ft.ScrollMode.AUTO, expand=True)
    board_holder = ft.Column([board], expand=True)
    view_mode = ft.Dropdown(
        label="表示", value="board", width=190,
        options=[ft.dropdown.Option("board", "全番号表"), ft.dropdown.Option("drawn", "当選番号のみ")],
        on_change=lambda e: refresh(),
    )
    manual = ft.TextField(
        label="手動入力（出た番号）", width=200, keyboard_type=ft.KeyboardType.NUMBER,
        on_submit=lambda e: manual_submit(),
        on_focus=lambda e: typing.update(on=True), on_blur=lambda e: typing.update(on=False),
    )
    start_text = ft.TextField(
        label="途中から開始（既に出た番号・カンマ区切り）", expand=True,
        on_focus=lambda e: typing.update(on=True), on_blur=lambda e: typing.update(on=False),
    )

    def ball(n: int, c: dict, on: bool = True, size: int = 60) -> ft.Container:
        return ft.Container(
            content=ft.Text(str(n), size=int(size * 0.42), weight=ft.FontWeight.BOLD, color=c["fg"]),
            width=size, height=size, border_radius=size / 2, alignment=ft.alignment.center,
            bgcolor=c["drawn"] if on else c["undrawn"],
        )

    def build_letters(c: dict, drawn: set) -> ft.Row:
        cols = []
        for i, letter in enumerate(BINGO_LETTERS):
            nums = range(i * 15 + 1, i * 15 + 16)
            cols.append(ft.Column(
                [ft.Text(letter, size=26, weight=ft.FontWeight.BOLD, color=c["accent"])]
                + [ball(n, c, n in drawn, 30) for n in nums],
                spacing=4, horizontal_alignment=ft.CrossAxisAlignment.CENTER, expand=True,
            ))
        return ft.Row(cols, alignment=ft.MainAxisAlignment.SPACE_EVENLY,
                      vertical_alignment=ft.CrossAxisAlignment.START)

    def use_letters() -> bool:
        return letters_active(settings, game.low, game.high, view_mode.value)

    def layout() -> dict:
        return {"size": size_tuple(settings.out_size),
                "footer": {"source": settings.footer_source, "time": settings.footer_time},
                "transparent": settings.transparent,
                "letters": use_letters()}

    def refresh(sound: str | None = None) -> None:
        c = settings.colors
        page.bgcolor = c["bg"]
        if not rolling["on"]:
            last = game.drawn[-1] if game.drawn else None
            big.value = "--" if last is None else str(last)
        big.color = c["accent"]
        recent.controls = [ball(n, c, True, 56) for n in reversed(game.drawn[-6:-1])]
        drawn = set(game.drawn)
        if view_mode.value == "drawn":
            board_holder.controls = [board]
            board.controls = [ball(n, c, True, 64) for n in sorted(game.drawn)]
        elif use_letters():
            board_holder.controls = [letter_view]
            letter_view.controls = [build_letters(c, drawn)]
        else:
            board_holder.controls = [board]
            board.controls = [ball(n, c, n in drawn, 64) for n in range(game.low, game.high + 1)]
        test_badge.visible = bool(settings.test_sequence.strip())
        status.value = f"{len(game.drawn)} 個出ています（残り {len(game.pool())}）"
        if session["ok"]:
            save_session(game)
        server.update(game.state(c, view_mode.value, layout()))
        page.update()
        if sound:
            play_sound(sound_path(sound, settings))

    def animate_roll(seconds: float, final: int) -> None:
        """抽選演出：指定秒数のあいだ、まだ出ていない番号をランダムに表示してから確定する。"""
        prev = [n for n in game.drawn if n != final]
        candidates = [n for n in range(game.low, game.high + 1) if n not in prev]
        end = time.time() + seconds
        while time.time() < end and candidates:
            big.value = str(random.choice(candidates))
            page.update()
            time.sleep(0.07)
        rolling["on"] = False
        refresh("end" if not game.pool() else "draw")

    def dialog_open() -> bool:
        return any(d.open for d in (dlg, reset_dlg, restore_dlg))

    def draw_auto(e):
        if rolling["on"] or dialog_open():
            return
        now = time.time()
        if now - last_draw["t"] < 0.4:
            return
        last_draw["t"] = now
        n = game.draw()
        if n is None:
            status.value = "すべての番号が出ました"
            page.update()
            return
        game.roll_id += 1
        game.roll_seconds = settings.roll_seconds
        if settings.roll_seconds <= 0:
            refresh("end" if not game.pool() else "draw")
            return
        rolling["on"] = True
        # 演出中はOBS側も同じ演出をする。表の確定は演出後
        server.update(game.state(settings.colors, view_mode.value, layout()))
        threading.Thread(target=animate_roll, args=(settings.roll_seconds, n), daemon=True).start()

    def manual_submit(e=None):
        if rolling["on"]:
            return
        nums = parse_numbers(manual.value)
        ok = [n for n in nums if game.accept(n, "manual")]
        manual.value = ""
        if ok:
            game.roll_id += 1
            game.roll_seconds = 0.0  # 手動入力は演出なし
        refresh("draw" if ok else None)
        if len(ok) < len(nums):
            notify("範囲外・出済みの番号は無視しました")

    def undo(e):
        if rolling["on"]:
            return
        game.undo()
        game.roll_id += 1
        game.roll_seconds = 0.0
        refresh()

    def do_reset(e):
        page.close(reset_dlg)
        if rolling["on"]:
            return
        game.reset()
        game.roll_id += 1
        game.roll_seconds = 0.0
        refresh()

    reset_dlg = ft.AlertDialog(
        modal=True,
        title=ft.Text("抽選履歴をリセットしますか？"),
        content=ft.Text("出た番号がすべて消えます。この操作は取り消せません。"),
        actions=[
            ft.TextButton("キャンセル", on_click=lambda e: page.close(reset_dlg)),
            ft.ElevatedButton("リセット", on_click=do_reset,
                              bgcolor=ft.Colors.RED_700, color=ft.Colors.WHITE),
        ],
    )

    def reset(e):
        if rolling["on"]:
            return
        page.open(reset_dlg)

    def preload(e):
        if rolling["on"]:
            return
        count = game.preload(parse_numbers(start_text.value))
        start_text.value = ""
        refresh()
        notify(f"{count} 件を登録しました")

    def copy_numbers(order: str):
        nums = sorted(game.drawn) if order == "asc" else list(game.drawn)
        if not nums:
            notify("コピーする番号がありません")
            return
        page.set_clipboard(", ".join(str(n) for n in nums))
        notify(f"{len(nums)} 件をコピーしました")

    # ---- 前回の抽選の復元 ----
    def start_fresh(e):
        page.close(restore_dlg)
        clear_session()
        session["ok"] = True
        refresh()

    def resume(e):
        page.close(restore_dlg)
        game.restore(saved["drawn"], saved["sources"])
        game.roll_id += 1
        game.roll_seconds = 0.0
        session["ok"] = True
        refresh()

    restore_dlg = ft.AlertDialog(
        modal=True,
        title=ft.Text("前回の抽選を再開しますか？"),
        content=ft.Text(f"出た番号 {len(saved['drawn']) if saved else 0} 個が保存されています。"),
        actions=[
            ft.TextButton("新規開始", on_click=start_fresh),
            ft.ElevatedButton("続きから再開", on_click=resume),
        ],
    )

    # ---- キーボードショートカット（Space: 抽選 / Ctrl+Z: 取り消し） ----
    def on_key(e: ft.KeyboardEvent):
        if typing["on"] or dialog_open():
            return
        key = (e.key or "").lower()
        if key in ("space", " "):
            draw_auto(None)
        elif key == "z" and e.ctrl:
            undo(None)

    page.on_keyboard_event = on_key

    # ---- 設定ダイアログ ----
    picker = ft.FilePicker()
    page.overlay.append(picker)
    pending = {"name": None}
    sound_labels = {
        k: ft.Text(settings.sounds.get(k) or "既定の音", size=12, expand=True)
        for k in ("draw", "end")
    }

    def on_picked(e):
        name = pending["name"]
        if not e.files or not name:
            return
        settings.sounds[name] = e.files[0].path
        settings.save()
        sound_labels[name].value = e.files[0].path
        page.update()

    picker.on_result = on_picked

    def pick_sound(name: str):
        pending["name"] = name
        picker.pick_files(allow_multiple=False, allowed_extensions=["wav"])

    def reset_sound(name: str):
        settings.sounds.pop(name, None)
        settings.save()
        sound_labels[name].value = "既定の音"
        page.update()

    f_low = ft.TextField(label="最小", value=str(settings.low), width=110)
    f_high = ft.TextField(label="最大", value=str(settings.high), width=110)
    f_colors = {k: ft.TextField(label=v, value=settings.colors.get(k, DEFAULT_COLORS[k]), width=160)
                for k, v in COLOR_LABELS.items()}

    def apply_preset(name):
        if name in PRESETS:
            for k, f in f_colors.items():
                f.value = PRESETS[name][k]
            page.update()

    dd_preset = ft.Dropdown(label="色のプリセット", width=220,
                            options=[ft.dropdown.Option(k) for k in PRESETS],
                            on_change=lambda e: apply_preset(e.control.value))
    f_roll = ft.TextField(label="抽選演出の秒数（0で演出なし）", value=str(settings.roll_seconds), width=260)
    dd_size = ft.Dropdown(label="OBS出力サイズ", value=settings.out_size, width=260,
                          options=[ft.dropdown.Option(k, v) for k, v in OUTPUT_SIZES.items()])
    sw_src = ft.Switch(label="フッターに直近の抽選方法を表示", value=settings.footer_source)
    sw_time = ft.Switch(label="フッターに現在時刻を表示（yyyy/mm/dd hh:mm:ss）", value=settings.footer_time)
    sw_transparent = ft.Switch(label="OBSの背景を透過する（クロマキー不要）", value=settings.transparent)
    sw_letters = ft.Switch(label="全番号表を B-I-N-G-O 表示にする（1〜75 のみ）", value=settings.bingo_letters)
    f_test = ft.TextField(label="動作確認用の出目（カンマ区切り。本番では空欄）", value=settings.test_sequence)
    f_port = ft.TextField(label="OBS出力ポート", value=str(settings.server_port), width=160,
                          on_change=lambda e: update_url())
    sw_server = ft.Switch(label="OBS用出力サーバーを起動", value=settings.server_on)
    url_text = ft.Text("", selectable=True, size=14, weight=ft.FontWeight.BOLD)
    copy_msg = ft.Text("", size=12)
    settings_error = ft.Text("", color=ft.Colors.RED)

    def obs_url() -> str:
        p = f_port.value.strip()
        return f"http://127.0.0.1:{p if p.isdigit() else settings.server_port}/"

    def update_url():
        url_text.value = obs_url()
        copy_msg.value = ""
        page.update()

    def copy_url(e):
        page.set_clipboard(obs_url())
        copy_msg.value = "コピーしました"
        page.update()

    def show_error(msg: str):
        settings_error.value = msg
        page.update()

    def save_settings(e):
        try:
            low, high, port = int(f_low.value), int(f_high.value), int(f_port.value)
            roll = float(f_roll.value)
        except ValueError:
            return show_error("数値を正しく入力してください")
        if low >= high:
            return show_error("最小は最大より小さくしてください")
        if not 1 <= port <= 65535:
            return show_error("ポートは 1〜65535 の数字にしてください")
        if roll < 0:
            return show_error("演出秒数は 0 以上にしてください")
        bad = [COLOR_LABELS[k] for k, f in f_colors.items() if not valid_color(f.value.strip())]
        if bad:
            return show_error("色は #RRGGBB の形式（例 #FF0000）で入力してください: " + "、".join(bad))

        if sw_server.value:
            try:
                server.start(port)
            except OSError:
                server.stop()
                return show_error(f"ポート {port} を使えませんでした。別の番号にするか、"
                                  "そのポートを使っているアプリを終了してください。")
        else:
            server.stop()

        settings.low, settings.high, settings.server_port = low, high, port
        settings.roll_seconds = roll
        settings.out_size = dd_size.value
        settings.footer_source, settings.footer_time = sw_src.value, sw_time.value
        settings.transparent, settings.bingo_letters = sw_transparent.value, sw_letters.value
        settings.colors = {k: f.value.strip() for k, f in f_colors.items()}
        settings.test_sequence = f_test.value
        settings.server_on = sw_server.value
        settings.save()
        game.low, game.high = low, high
        game.trim_to_range()
        game.sequence = parse_numbers(settings.test_sequence)
        page.close(dlg)
        refresh()

    def sound_row(name: str, title: str) -> ft.Row:
        return ft.Row([
            ft.Text(title, width=80),
            sound_labels[name],
            ft.OutlinedButton("差し替え(wav)", on_click=lambda e, n=name: pick_sound(n)),
            ft.TextButton("既定に戻す", on_click=lambda e, n=name: reset_sound(n)),
        ])

    dlg = ft.AlertDialog(
        modal=True,
        title=ft.Text("設定"),
        content=ft.Column([
            ft.Row([f_low, f_high]),
            ft.Row([dd_preset]),
            ft.Text("色（#RRGGBB）", weight=ft.FontWeight.BOLD),
            ft.Row([f_colors["bg"], f_colors["fg"], f_colors["accent"]], wrap=True),
            ft.Row([f_colors["drawn"], f_colors["undrawn"]], wrap=True),
            ft.Text("表示", weight=ft.FontWeight.BOLD),
            sw_transparent,
            sw_letters,
            ft.Text("抽選演出・OBS出力", weight=ft.FontWeight.BOLD),
            ft.Row([f_roll, dd_size]),
            ft.Text("OBSのブラウザソースは、選んだ出力サイズと同じ幅・高さに設定してください。", size=12),
            sw_src,
            sw_time,
            ft.Text("効果音（wav のみ）", weight=ft.FontWeight.BOLD),
            sound_row("draw", "抽選音"),
            sound_row("end", "終了音"),
            ft.Divider(),
            sw_server,
            f_port,
            ft.Row([ft.Text("OBSに貼るURL:"), url_text,
                    ft.OutlinedButton("URLをコピー", icon=ft.Icons.CONTENT_COPY, on_click=copy_url),
                    copy_msg], wrap=True, spacing=8),
            f_test,
            settings_error,
        ], scroll=ft.ScrollMode.AUTO, height=600, tight=True, width=680),
        actions=[
            ft.TextButton("キャンセル", on_click=lambda e: page.close(dlg)),
            ft.ElevatedButton("保存", on_click=save_settings),
        ],
    )

    def open_settings(e):
        settings_error.value = ""
        update_url()
        page.open(dlg)

    top = ft.Row(
        [
            ft.Container(
                ft.Column([big], alignment=ft.MainAxisAlignment.CENTER,
                          horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                expand=3, height=240,
            ),
            ft.Container(
                ft.Column([test_badge, status, ft.Text("直近の番号", size=14), recent], spacing=8),
                expand=2, height=240, padding=ft.padding.only(left=12),
            ),
        ],
        height=240,
    )
    copy_buttons = [
        ft.OutlinedButton("抽選順にコピー", icon=ft.Icons.CONTENT_COPY, on_click=lambda e: copy_numbers("draw")),
        ft.OutlinedButton("昇順にコピー", icon=ft.Icons.CONTENT_COPY, on_click=lambda e: copy_numbers("asc")),
    ]
    controls = ft.Column([
        ft.Row([
            ft.ElevatedButton("抽選", icon=ft.Icons.PLAY_ARROW, on_click=draw_auto, height=48),
            manual,
            ft.OutlinedButton("入力", on_click=manual_submit),
            ft.OutlinedButton("取り消し", icon=ft.Icons.UNDO, on_click=undo),
            ft.OutlinedButton("リセット", icon=ft.Icons.REFRESH, on_click=reset),
            view_mode,
        ], wrap=True),
        ft.Row([
            start_text,
            ft.OutlinedButton("途中から開始", on_click=preload),
            *copy_buttons,
            ft.IconButton(ft.Icons.SETTINGS, tooltip="設定", on_click=open_settings),
        ], wrap=True),
    ])

    page.add(ft.Column([top, controls, board_holder], expand=True, spacing=10))
    refresh()

    if saved and saved["drawn"]:
        page.open(restore_dlg)
    if settings.server_on:
        try:
            server.start(settings.server_port)
        except OSError:
            notify(f"OBS用出力サーバーを起動できませんでした（ポート {settings.server_port}）")


if __name__ == "__main__":
    ft.app(target=main)
