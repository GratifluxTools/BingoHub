# BingoHub

OBS で配信しながら使えるビンゴ抽選アプリです。
Windows（x64）と Linux（x64・arm64）向けに GitHub Actions でビルドできます。

[日本語](#日本語) | [English](#english)

---

## 日本語

### 目次
- [主な機能](#主な機能)
- [OBS に表示する方法（推奨）](#obs-に表示する方法推奨)
- [ウィンドウキャプチャで出す方法](#ウィンドウキャプチャで出す方法)
- [物理抽選との併用](#物理抽選との併用)
- [設定ファイルの場所](#設定ファイルの場所)
- [ビルドと開発](#ビルドと開発)
- [動作確認用の出目について](#動作確認用の出目について)

<a id="主な機能"></a>
### 主な機能

- **大きな番号表示**：抽選した番号を画面いっぱいに表示し、直近の番号を横に並べます。
- **抽選**：ランダムに抽選します（既に出た番号は出ません）。
- **手動入力**：物理抽選機などで出た番号を入力します。範囲外・出済みの番号は無視されます。
- **途中から開始**：既に出ている番号をまとめて登録して再開できます。
- **表示切り替え**：「全番号表」（出た番号が色付き）と「当選番号のみ」（出た番号だけを並べる）を選べます。
- **取り消し・リセット**：直前の番号を取り消せます。リセットは確認ダイアログを挟みます。
- **キーボード操作**：`Space` で抽選、`Ctrl+Z` で取り消し（入力欄にフォーカスがある間は無効）。
- **途中再開**：抽選のたびに履歴を自動保存します。起動時に「続きから再開」か「新規開始」を選べます。
- **番号のコピー**：「抽選順にコピー」「昇順にコピー」で、既出番号をチャットや概要欄に貼れます。
- **B-I-N-G-O 表示**：設定で「全番号表を B-I-N-G-O 表示にする」をオンにすると、1〜15 を B、16〜30 を I…の列に分けて表示します（1〜75 のときのみ）。
- **色の変更**：背景・文字・大きい番号・出た番号・未出の番号の色を `#RRGGBB` で指定できます。「ダーク」「ライト」「配信用グリーンバック」のプリセットがあります。
- **効果音**：抽選音と終了音を標準搭載。設定から wav ファイルに差し替えられます（mp3/ogg は非対応。「既定に戻す」で元に戻せます）。
- **OBS 出力**：設定で「OBS用出力サーバーを起動」をオンにすると、下記の手順で OBS に表示できます。縦長の出力サイズ（1080×1920）を選ぶと、番号を上に積む縦型レイアウトになります。

<a id="obs-に表示する方法推奨"></a>
### OBS に表示する方法（推奨）

1. BingoHub の設定を開き「OBS用出力サーバーを起動」をオンにして保存します。
2. 設定に表示された URL（既定は `http://127.0.0.1:8765/`）の「URLをコピー」を押し、OBS のソース追加で「ブラウザ」を選んで貼り付けます。
3. 幅・高さは、設定で選んだ「OBS出力サイズ」と同じ値にします（既定は 1920×1080）。
4. 背景を透過したい場合は、設定の「OBSの背景を透過する」をオンにします。クロマキーは不要です。背景を緑にしたい場合は「配信用グリーンバック」プリセットとクロマキーの組み合わせも使えます。

> 配信中の番号はアプリ側の操作で即座に反映されます（OBS へはサーバーからの push で届きます）。

<a id="ウィンドウキャプチャで出す方法"></a>
### ウィンドウキャプチャで出す方法

OBS の「ウィンドウキャプチャ」で BingoHub を選ぶこともできます。その場合は表示を「当選番号のみ」にしたり、BingoHub を別モニターに置いて全画面表示にすると見やすくなります。

<a id="物理抽選との併用"></a>
### 物理抽選との併用

1. 物理的に番号を引いたら、手動入力欄に番号を入れて「入力」（`Enter` でも可）。
2. 途中から始める場合は、既に出た番号を「途中から開始」に入れて登録します。
3. 「表示」を「当選番号のみ」にすると、当たった番号だけが並びます。

<a id="設定ファイルの場所"></a>
### 設定ファイルの場所

- **Windows**: `C:\Users\<ユーザー名>\.bingohub\`
- **Linux**: `~/.bingohub/`

設定（`settings.json`）と効果音（`sounds/`）がここに保存されます。抽選の途中経過は `session.json` に自動保存されます。

<a id="ビルドと開発"></a>
### ビルドと開発

**ローカルで動かす（開発者向け）**
```bash
pip install -r requirements.txt pytest
python -m pytest tests -q
python main.py
```

**GitHub Actions でビルドする**
GitHub の Actions タブから「Build」を手動実行すると、3 種類のビルド（Windows x64・Linux x64・Linux arm64）が成果物（zip）として作られます。Release を公開すると、そのファイルが Release に自動で添付されます。

<a id="動作確認用の出目について"></a>
### 動作確認用の出目について

設定の「動作確認用の出目」は、アプリの動作を確かめるために番号の順番を決めるための機能です。配信や本番の抽選では必ず空欄にしてください。値が残っている間は、メイン画面の上部に警告が表示されます。

---

## English

### Contents
- [Features](#features)
- [Displaying in OBS (Recommended)](#displaying-in-obs-recommended)
- [Using Window Capture](#using-window-capture)
- [Using with a Physical Bingo Machine](#using-with-a-physical-bingo-machine)
- [Configuration File Location](#configuration-file-location)
- [Build and Development](#build-and-development)
- [Test Draw Order](#test-draw-order)

<a id="features"></a>
### Features

- **Large number display**: Shows the drawn number full-screen with recent numbers lined up alongside it.
- **Random draw**: Draws numbers at random without duplicates.
- **Manual input**: Enter numbers drawn from a physical bingo machine. Out-of-range or already-drawn numbers are ignored.
- **Start mid-game**: Register already-drawn numbers in bulk to resume an ongoing game.
- **Display modes**: Switch between "Full Board" (drawn numbers highlighted) and "Drawn Numbers Only" (lists only the drawn numbers).
- **Undo & Reset**: Undo the last drawn number. Resetting asks for confirmation first.
- **Keyboard shortcuts**: `Space` to draw, `Ctrl+Z` to undo (disabled while an input field has focus).
- **Auto-resume**: History is saved automatically after every draw. On startup, choose between resuming the previous session or starting fresh.
- **Copy numbers**: Copy drawn numbers in draw order or ascending order to paste into chat or stream descriptions.
- **B-I-N-G-O layout**: Enable "B-I-N-G-O layout for full board" in Settings to group numbers into columns (1–15 under B, 16–30 under I, etc.; available for 1–75 only).
- **Custom colors**: Customize colors for the background, text, large number, drawn numbers, and undrawn numbers using `#RRGGBB` hex codes. Includes "Dark", "Light", and "Green Screen for Streaming" presets.
- **Sound effects**: Built-in draw and finish sounds. Replace them with custom `.wav` files in Settings (`mp3`/`ogg` are not supported; you can reset to defaults anytime).
- **OBS output**: Enable "Start OBS output server" in Settings to display the board in OBS (see below). Choosing a vertical output size (1080×1920) switches to a vertical layout that stacks numbers upward.

<a id="displaying-in-obs-recommended"></a>
### Displaying in OBS (Recommended)

1. Open BingoHub Settings, enable **Start OBS output server**, and save.
2. Click **Copy URL** next to the displayed URL (default: `http://127.0.0.1:8765/`). In OBS, add a **Browser** source and paste the URL.
3. Set the Width and Height to match the **OBS output size** selected in Settings (default: 1920×1080).
4. For a transparent background, enable **Transparent OBS background** in Settings (no chroma key needed). If you prefer a green background, you can use the "Green Screen for Streaming" preset with a chroma key filter.

> Numbers update immediately in OBS via server push as you operate the app.

<a id="using-window-capture"></a>
### Using Window Capture

You can also capture BingoHub using OBS **Window Capture**. For best readability, switch the display mode to "Drawn Numbers Only" or place BingoHub in fullscreen on a secondary monitor.

<a id="using-with-a-physical-bingo-machine"></a>
### Using with a Physical Bingo Machine

1. After drawing a physical number, type it into the manual input field and click **Enter** (or press `Enter`).
2. If starting mid-game, enter the already-drawn numbers in **Start mid-game**.
3. Set the display mode to **Drawn Numbers Only** to show only the drawn numbers.

<a id="configuration-file-location"></a>
### Configuration File Location

- **Windows**: `C:\Users\<username>\.bingohub\`
- **Linux**: `~/.bingohub/`

Settings (`settings.json`) and sound effects (`sounds/`) are stored here. Ongoing draw history is automatically saved to `session.json`.

<a id="build-and-development"></a>
### Build and Development

**Run locally**
```bash
pip install -r requirements.txt pytest
python -m pytest tests -q
python main.py
```

**Build with GitHub Actions**
Manually run the **Build** workflow from the GitHub Actions tab to generate three build artifacts (Windows x64, Linux x64, Linux arm64) as `.zip` files. Publishing a Release automatically builds and attaches these files to the Release.

<a id="test-draw-order"></a>
### Test Draw Order

The "Test draw order" option in Settings lets you specify a fixed sequence of numbers to verify app behavior. Make sure to leave this field blank during live streams or actual draws. While a value is set, a warning banner is displayed at the top of the main screen.

---

## License

This project is released under the MIT License. See the [LICENSE](LICENSE) file.
