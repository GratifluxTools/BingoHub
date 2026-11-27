"""BingoHub のUI（Flet）。"""
import flet as ft

from core import (DEFAULT_COLORS, Bingo, DisplayServer, Settings, ensure_default_sounds,
                  parse_numbers, play_sound, sound_path)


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

    big = ft.Text("--", size=110, weight=ft.FontWeight.BOLD)
    status = ft.Text("", size=16)
    recent = ft.Row(wrap=True, spacing=8, run_spacing=8)
    board = ft.GridView(expand=True, max_extent=76, spacing=6, run_spacing=6, child_aspect_ratio=1.0)
    view_mode = ft.Dropdown(
        label="表示", value="board", width=190,
        options=[ft.dropdown.Option("board", "全番号表"), ft.dropdown.Option("drawn", "当選番号のみ")],
        on_change=lambda e: refresh(),
    )
    manual = ft.TextField(label="手動入力（出た番号）", width=200,
                          keyboard_type=ft.KeyboardType.NUMBER, on_submit=lambda e: manual_submit())
    start_text = ft.TextField(label="途中から開始（既に出た番号・カンマ区切り）", expand=True)

    def ball(n: int, c: dict, on: bool = True, size: int = 60) -> ft.Container:
        return ft.Container(
            content=ft.Text(str(n), size=int(size * 0.42), weight=ft.FontWeight.BOLD, color=c["fg"]),
            width=size, height=size, border_radius=size / 2, alignment=ft.alignment.center,
            bgcolor=c["drawn"] if on else c["undrawn"],
        )

    def refresh(sound: str | None = None) -> None:
        c = settings.colors
        last = game.drawn[-1] if game.drawn else None
        big.value = "--" if last is None else str(last)
        big.color = c["accent"]
        recent.controls = [ball(n, c, True, 56) for n in reversed(game.drawn[-9:-1])]
        if view_mode.value == "drawn":
            board.controls = [ball(n, c, True, 64) for n in sorted(game.drawn)]
        else:
            drawn = set(game.drawn)
            board.controls = [ball(n, c, n in drawn, 64) for n in range(game.low, game.high + 1)]
        status.value = f"{len(game.drawn)} 個出ています（残り {len(game.pool())}）"
        server.update(game.state(c, view_mode.value))
        page.update()
        if sound:
            play_sound(sound_path(sound, settings))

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
        picker.pick_files(allow_multiple=False, allowed_extensions=["wav"])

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
    f_test = ft.TextField(label="動作確認用の出目（カンマ区切り。本番では空欄）", value=settings.test_sequence)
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
            ft.OutlinedButton("差し替え(wav)", on_click=lambda e, n=name: pick_sound(n)),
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
            ft.Text("効果音（wav のみ）", weight=ft.FontWeight.BOLD),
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

    top = ft.Row(
        [
            ft.Container(
                ft.Column([big], alignment=ft.MainAxisAlignment.CENTER,
                          horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                expand=3, height=240,
            ),
            ft.Container(
                ft.Column([status, ft.Text("直近の番号", size=14), recent], spacing=8),
                expand=2, height=240, padding=ft.padding.only(left=12),
            ),
        ],
        height=240,
    )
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
            ft.IconButton(ft.Icons.SETTINGS, tooltip="設定", on_click=open_settings),
        ]),
    ])

    page.add(ft.Column([top, controls, board], expand=True, spacing=10))

    if settings.server_on:
        server.start(settings.server_port)
    refresh()


if __name__ == "__main__":
    ft.app(target=main)
