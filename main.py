"""BingoHub のUI（Flet）。"""
import base64

import flet as ft

from core import (DEFAULT_COLORS, Bingo, DisplayServer, Settings, ensure_default_sounds,
                  parse_numbers, sound_path)


def main(page: ft.Page):
    page.title = "BingoHub"
    page.padding = 16
    page.theme_mode = ft.ThemeMode.DARK
    page.scroll = ft.ScrollMode.AUTO

    settings = Settings.load()
    ensure_default_sounds()
    game = Bingo(settings.low, settings.high)
    game.sequence = parse_numbers(settings.test_sequence)
    server = DisplayServer()
    audio = ft.Audio(autoplay=False)
    page.overlay.append(audio)

    big = ft.Text("--", size=160, weight=ft.FontWeight.BOLD)
    status = ft.Text("")
    recent = ft.Row(wrap=True, spacing=6, run_spacing=6)
    board = ft.Row(wrap=True, spacing=4, run_spacing=4)
    view_mode = ft.Dropdown(
        label="表示", value="board", width=180,
        options=[ft.dropdown.Option("board", "全番号表"), ft.dropdown.Option("drawn", "当選番号のみ")],
        on_change=lambda e: refresh(),
    )
    manual = ft.TextField(label="手動入力（出た番号）", width=200,
                          keyboard_type=ft.KeyboardType.NUMBER, on_submit=lambda e: manual_submit())
    start_text = ft.TextField(label="途中から開始（既に出た番号・カンマ区切り）", expand=True)

    def chip(n: int, c: dict, on: bool = True) -> ft.Container:
        return ft.Container(
            content=ft.Text(str(n), size=18, weight=ft.FontWeight.BOLD, color=c["fg"]),
            width=52, height=52, border_radius=26, alignment=ft.alignment.center,
            bgcolor=c["drawn"] if on else c["undrawn"],
        )

    def play(name: str) -> None:
        audio.src_base64 = base64.b64encode(sound_path(name, settings).read_bytes()).decode()
        audio.update()
        audio.play()

    def refresh(sound: str | None = None) -> None:
        c = settings.colors
        last = game.drawn[-1] if game.drawn else None
        big.value = "--" if last is None else str(last)
        big.color = c["accent"]
        recent.controls = [chip(n, c) for n in reversed(game.drawn[-6:-1])]
        if view_mode.value == "drawn":
            board.controls = [chip(n, c) for n in sorted(game.drawn)]
        else:
            drawn = set(game.drawn)
            board.controls = [chip(n, c, n in drawn) for n in range(game.low, game.high + 1)]
        remain = len(game.pool())
        status.value = f"{len(game.drawn)} 個出ています（残り {remain}）"
        server.update(game.state(c, view_mode.value))
        page.update()
        if sound:
            play(sound)

    def draw_auto(e):
        n = game.draw()
        if n is None:
            status.value = "すべての番号が出ました"
            page.update()
            return
        refresh("end" if not game.pool() else "draw")

    def manual_submit(e=None):
        nums = parse_numbers(manual.value)
        ok = [n for n in nums if game.accept(n)]
        manual.value = ""
        refresh("draw" if ok else None)
        if len(ok) < len(nums):
            status.value += "（範囲外・出済みの番号は無視しました）"
            page.update()

    def undo(e):
        game.undo()
        refresh()

    def reset(e):
        game.reset()
        refresh()

    def preload(e):
        count = game.preload(parse_numbers(start_text.value))
        start_text.value = ""
        refresh()
        status.value += f"（{count} 件を登録）"
        page.update()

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
        picker.pick_files(allow_multiple=False, allowed_extensions=["wav", "mp3", "ogg"])

    def reset_sound(name: str):
        settings.sounds.pop(name, None)
        settings.save()
        sound_labels[name].value = "既定の音"
        page.update()

    f_low = ft.TextField(label="最小", value=str(settings.low), width=110)
    f_high = ft.TextField(label="最大", value=str(settings.high), width=110)
    labels = {"bg": "背景", "fg": "文字", "accent": "大きい番号", "drawn": "出た番号", "undrawn": "未出の番号"}
    f_colors = {k: ft.TextField(label=v, value=settings.colors.get(k, DEFAULT_COLORS[k]), width=160)
                for k, v in labels.items()}
    f_test = ft.TextField(label="動作確認用の出目（カンマ区切り。本番では空欄）",
                          value=settings.test_sequence, multiline=False)
    f_port = ft.TextField(label="OBS出力ポート", value=str(settings.server_port), width=160)
    sw_server = ft.Switch(label="OBS用出力サーバーを起動", value=settings.server_on)
    settings_error = ft.Text("", color=ft.Colors.RED)

    def save_settings(e):
        try:
            low, high, port = int(f_low.value), int(f_high.value), int(f_port.value)
            if low >= high:
                raise ValueError
        except ValueError:
            settings_error.value = "数値を正しく入力してください（最小 < 最大）"
            page.update()
            return
        settings.low, settings.high, settings.server_port = low, high, port
        settings.colors = {k: f.value.strip() for k, f in f_colors.items()}
        settings.test_sequence = f_test.value
        settings.server_on = sw_server.value
        settings.save()
        game.low, game.high = low, high
        game.drawn = [n for n in game.drawn if game.in_range(n)]
        game.sequence = parse_numbers(settings.test_sequence)
        if settings.server_on:
            server.start(port)
        else:
            server.stop()
        page.close(dlg)
        refresh()

    def sound_row(name: str, title: str) -> ft.Row:
        return ft.Row([
            ft.Text(title, width=80),
            sound_labels[name],
            ft.OutlinedButton("差し替え", on_click=lambda e, n=name: pick_sound(n)),
            ft.TextButton("既定に戻す", on_click=lambda e, n=name: reset_sound(n)),
        ])

    dlg = ft.AlertDialog(
        modal=True,
        title=ft.Text("設定"),
        content=ft.Column([
            ft.Row([f_low, f_high]),
            ft.Text("色（#RRGGBB）", weight=ft.FontWeight.BOLD),
            ft.Row([f_colors["bg"], f_colors["fg"], f_colors["accent"]], wrap=True),
            ft.Row([f_colors["drawn"], f_colors["undrawn"]], wrap=True),
            ft.Text("効果音（wav / mp3 / ogg）", weight=ft.FontWeight.BOLD),
            sound_row("draw", "抽選音"),
            sound_row("end", "終了音"),
            ft.Divider(),
            sw_server,
            f_port,
            f_test,
            settings_error,
        ], scroll=ft.ScrollMode.AUTO, height=520, tight=True, width=640),
        actions=[
            ft.TextButton("キャンセル", on_click=lambda e: page.close(dlg)),
            ft.ElevatedButton("保存", on_click=save_settings),
        ],
    )

    def open_settings(e):
        settings_error.value = ""
        page.open(dlg)

    page.add(
        ft.Row([
            ft.Container(big, expand=2, alignment=ft.alignment.center),
            ft.Column([status, ft.Text("直近の番号"), recent], expand=3),
        ]),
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
            ft.IconButton(ft.Icons.SETTINGS, tooltip="設定", on_click=open_settings),
        ]),
        board,
    )

    if settings.server_on:
        server.start(settings.server_port)
    refresh()


if __name__ == "__main__":
    ft.app(target=main)
