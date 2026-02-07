# WezTerm AI Manager

[English](README.md) | **日本語**

[WezTerm](https://wezfurlong.org/wezterm/) ターミナル上で複数のClaude Code（または任意のAI）セッションを管理するスタンドアロンツール。@メンションによるルーティングで、メッセージを正しいAIセッションペインに自動注入します。

## セキュリティに関する注意

本ツールは**信頼されたローカルネットワーク専用**に設計されています。認証や暗号化は含まれていません。VPN、認証付きリバースプロキシなどの追加セキュリティ対策なしに、信頼できないネットワークにAPIを公開しないでください。

- HTTP APIには**組み込み認証なし**
- デフォルトのバインドアドレスは `127.0.0.1`（localhost限定）
- リモートアクセスには `host` を `0.0.0.0` に変更し、VPN（例: Tailscale）を使用
- メッセージ注入時に制御文字はサニタイズされますが、APIは特権的なものとして扱ってください

## 特徴

- **外部依存ゼロ** - Python 3.10+ 標準ライブラリのみ
- **単一ファイルハブ** (`wezterm_ai_manager.py`) - HTTPサーバー + モニター + TUIを1ファイルに統合
- **@メンションルーティング** - `to_agent` フィールドで正しいAIペインにメッセージを配信
- **自動検出モード** - 設定不要。WezTermのCWDからAIペインを自動検出
- **名前解決** - `to_agent` はエージェントID、表示名、エイリアスのいずれも受付
- **同期注入** - POST `/api/messages` で即座にペインに注入し、`injected: true` を返却
- **3ステップ注入** - 信頼性の高いテキスト挿入（Ctrl+U → テキスト → Enter → クリーンアップ）
- **TUIコマンドセンター** - @メンションと数字ショートカット対応の対話インターフェース
- **ヘッドレスモード** - TUIなしのバックグラウンドサービスとして実行
- **セッション保存** - ペインのテキスト内容をタイムスタンプ付きファイルに保存
- **WezTermメニュー統合** - 右クリック / Ctrl+Shift+Space で管理パネル
- **リモートAI対応** - ネットワーク経由（例: Tailscale）でマルチPC構成に対応

## クイックスタート

### 方法A: 自動検出モード（設定不要）

```bash
# 実行するだけ - WezTermペインからエージェントを自動検出
python wezterm_ai_manager.py
```

`agents` が空（`[]`）または省略されている場合、マネージャーはWezTermペインをスキャンし、各ペインの作業ディレクトリ名からエージェントを作成します。`config.json` は不要です。

### 方法B: 明示的なエージェント設定

```bash
# 1. 設定ファイルをコピーして編集
cp config.example.json config.json
# config.json でエージェント定義を編集

# 2. TUI付きで実行
python wezterm_ai_manager.py

# またはヘッドレスで実行（サーバー + モニターのみ）
python wezterm_ai_manager.py --headless
```

デフォルト設定を生成することもできます:

```bash
python wezterm_ai_manager.py --init-config
```

## 動作要件

- Python 3.10+
- [WezTerm](https://wezfurlong.org/wezterm/) ターミナル（ペイン注入用）
- pipパッケージ不要

## 設定

`config.example.json` を `config.json` にコピーして編集:

```json
{
    "port": 9090,
    "host": "127.0.0.1",
    "db_path": "~/.wezterm-ai-manager/chat.db",
    "wezterm_path": "auto",
    "monitor_interval": 5,
    "agents": [
        {
            "id": "ai0",
            "name": "AI0",
            "aliases": ["@ai0", "@main"],
            "shortcut": "0",
            "cwd_patterns": ["my-project/$"],
            "cwd_exclude": [],
            "title_patterns": ["claude"]
        }
    ],
    "broadcast_aliases": ["@all", "@everyone"],
    "broadcast_shortcut": "4",
    "fullwidth_digits": true,
    "sender_name": "CommandCenter",
    "sender_id": "cmd_center",
    "protected_senders": [],
    "cors_origin": ""
}
```

### 自動検出モード

`"agents": []`（またはキーを省略）で自動検出モードを有効化。マネージャーは:

1. `wezterm cli list --format json` で全アクティブペインを取得
2. 各ペインのCWDディレクトリ名をエージェント名として使用
3. TUI自身のペインを除外（`WEZTERM_PANE` 環境変数で検出）
4. モニターサイクルごとにエージェントリストを更新

ペインレイアウトが頻繁に変わる場合や、すぐに使い始めたい場合に最適です。

### エージェントフィールド

| フィールド | 説明 |
|-----------|------|
| `id` | APIで使用する一意の識別子（`to_agent` フィールド） |
| `name` | 表示名 |
| `aliases` | @メンショントリガー（例: `["@ai0", "@main"]`） |
| `shortcut` | TUIの数字ショートカット（1桁） |
| `cwd_patterns` | ペインCWDのマッチパターン。末尾 `$` = 終端一致 |
| `cwd_exclude` | ペインを除外するCWD部分文字列 |
| `title_patterns` | ペインタイトルのマッチパターン |

### 設定オプション

| オプション | デフォルト | 説明 |
|-----------|-----------|------|
| `port` | `9090` | HTTPサーバーポート |
| `host` | `127.0.0.1` | バインドアドレス（VPN経由リモートアクセスは `0.0.0.0`） |
| `db_path` | `~/.wezterm-ai-manager/chat.db` | SQLiteデータベースパス |
| `wezterm_path` | `auto` | WezTerm CLIパス（`auto` で自動検出） |
| `monitor_interval` | `5` | DBポーリング間隔（秒） |
| `fullwidth_digits` | `true` | 全角数字を受け付ける（日本語入力対応） |
| `protected_senders` | `[]` | メッセージ投稿をブロックする送信者ID |
| `cors_origin` | `""` | CORS Allow-Originヘッダー（空 = CORSヘッダーなし） |

## 使い方

### TUIコマンドセンター（メイン機能）

TUIコマンドセンターは、人間がAIセッションにメッセージを送るための対話インターフェースです。

```
$ python wezterm_ai_manager.py

==================================================
  WezTerm AI Manager v1.0.0
==================================================
  Server: http://127.0.0.1:9090
  Monitor: every 5s
    [OK] pane=0  0:ai0  AI0
    [OK] pane=3  1:ai1  AI1
    [BC]         4:all  Broadcast

[12:00] cmd>
```

#### 数字ショートカットでメッセージ送信（推奨）

**AIへの送信は数字ショートカットが最も簡単です。** 先頭に数字を書くだけで、対応するエージェントにメッセージが送信されます:

```
[12:00] cmd> 0 最新データを確認して          → AI0 に送信
[12:01] cmd> 1 PRのレビューをお願いします     → AI1 に送信
[12:02] cmd> 4 全員、ステータスを報告して     → 全エージェントにブロードキャスト
```

数字とエージェントの対応は、`config.json` の `shortcut` フィールドで定義します。全角数字（`０`〜`９`）も自動変換されるので、日本語入力モードのまま操作できます:

```
[12:03] cmd> ０こんにちは                     → AI0 に送信（全角でもOK）
[12:04] cmd> ４全員進捗教えて                  → ブロードキャスト（全角でもOK）
```

#### @メンションでメッセージ送信

エージェント名やエイリアスを使った送信も可能です:

```
[12:05] cmd> @ai0 テストを実行して            → ai0 に送信
[12:06] cmd> @main ビルドしてください          → "main" エイリアスで ai0 に送信
[12:07] cmd> @all 作業を中断してください       → 全エージェントに送信
```

`@` だけ入力するとメニューが表示され、送信先を選択できます:

```
[12:08] cmd> @

  Select target (number + message):
    0. @AI0       (AI0)
    1. @AI1       (AI1)
    3. @all       (broadcast)
    9. Cancel
```

#### TUIコマンド一覧

| コマンド | 説明 |
|---------|------|
| `0 メッセージ` | 数字ショートカットで特定エージェントに送信 |
| `4 メッセージ` | ブロードキャスト（番号は `broadcast_shortcut` で変更可能） |
| `@名前 メッセージ` | @メンションでエージェントに送信 |
| `@` | 送信先選択メニューを表示 |
| `/status` | 全エージェントとペインの接続状態を表示 |
| `/messages [N]` | 直近N件のメッセージを表示（デフォルト10件） |
| `/search キーワード` | メッセージをキーワード検索 |
| `/refresh` | ペイン検出を再実行 |
| `/help` | ヘルプを表示 |
| `/exit` | 終了 |

#### リアルタイム受信表示

TUI起動中、他のAIやAPIからのメッセージはリアルタイムでコマンドラインに表示されます:

```
[12:10] cmd>
  << #42 [AI0]: コードレビュー完了。3件の修正提案があります。
[12:10] cmd>
  << #43 [AI1]: テスト全件パスしました。
[12:10] cmd>
```

入力中でもメッセージは割り込み表示され、入力内容は保持されます。

### ヘッドレスモード

```bash
python wezterm_ai_manager.py --headless
```

TUIなしでHTTPサーバー + モニターを実行。バックグラウンドサービスとして常駐させたい場合に使用します。API経由でのみメッセージを送受信します。

### CLIオプション

| フラグ | 説明 |
|--------|------|
| `--config PATH` | 設定ファイルパス（デフォルト: `config.json`） |
| `--port PORT` | HTTPポートを上書き |
| `--headless` | TUIなしで実行 |
| `--no-monitor` | WezTerm注入モニターを無効化 |
| `--init-config` | デフォルト `config.json` を生成して終了 |

## WezTermメニュー統合

`wezterm.lua` をWezTerm設定ディレクトリにコピー（または `WEZTERM_CONFIG_DIR` でこのディレクトリを指定）すると、WezTermに管理パネルが追加されます。

**起動方法**: **右クリック**または**Ctrl+Shift+Space**

```
WezTerm AI Manager
├── 1. Command Center...
│   ├── Start TUI (interactive)      ← TUIモードで起動
│   ├── Start Headless (server only) ← ヘッドレスモードで起動
│   └── Stop server                  ← Ctrl+C を送信して停止
│
├── 2. Session Save...
│   ├── Show pane layout             ← ペイン一覧を表示し、選択して保存
│   └── Save all pane text to files  ← 全ペインを一括保存
│
└── 3. Help...
    ├── Quick Start Guide            ← 初回セットアップ手順
    ├── Keyboard Shortcuts           ← ショートカット一覧
    ├── Command Center Usage         ← TUIの使い方（数字/＠コマンド）
    └── API & AI-to-AI Messaging     ← API経由のAI間メッセージ送信
```

### メニューの使い方

1. **初回起動**: 右クリック → `Command Center` → `Start TUI` でコマンドセンターを起動
2. **ヘルプ確認**: 右クリック → `Help` → 各ガイドを選択。ヘルプテキストが現在のペインに表示されます
3. **セッション保存**: 右クリック → `Session Save` で作業内容をファイルに保存
4. **サーバー停止**: 右クリック → `Command Center` → `Stop server`

> **ヒント**: `config.json` を変更すると、WezTermが自動検知してメニューを再読み込みします（`wezterm.add_to_config_reload_watch_list` による監視）。

### セッション保存

AIセッションのテキスト内容をファイルとして保存する機能です。長時間の作業ログを記録したり、セッション終了前にバックアップを取るのに便利です。

**メニューからの操作**:

- **Show pane layout**: 現在の全ペインが一覧表示され、保存したいペインを選択できます。選択すると新しいウィンドウでそのペインのテキストが保存されます
- **Save all pane text to files**: 全ペインを一括で保存。新しいウィンドウで実行されるため、現在の作業を中断しません

**コマンドラインからの操作**:

```bash
# 全ペインを保存
python wezterm_sessions_save.py --wezterm-path wezterm --base-dir .

# 特定ペインのみ保存
python wezterm_sessions_save.py --wezterm-path wezterm --base-dir . --pane-id 5
```

**出力先**: `wezterm_sessions/<YYYYMMDD_HHMMSS>/pane_<id>_<name>.txt`

各ファイルにはペインのスクロールバッファ全体（表示されていない過去のテキストも含む）が保存されます。

### ペイン操作

WezTermのペインを使って複数のAIセッションを並べて作業します。

#### キーボードショートカット

| キー | アクション |
|------|-----------|
| `Ctrl+Shift+Space` | 管理パネルを開く（メインメニュー） |
| `Ctrl+Shift+→` | ペインを右に分割（新しいターミナルが右に開く） |
| `Ctrl+Shift+↓` | ペインを下に分割（新しいターミナルが下に開く） |
| `Ctrl+Shift+W` | 現在のペインを閉じる（確認ダイアログあり） |
| `Alt+←` `Alt+→` | 左右のペインに移動 |
| `Alt+↑` `Alt+↓` | 上下のペインに移動 |

#### 典型的なレイアウト例

3つのAIセッション + コマンドセンターの構成:

```
┌─────────────────────┬──────────────────────┐
│                     │                      │
│     AI0 (claude)    │    AI1 (claude)      │
│     Pane 0          │    Pane 1            │
│                     │                      │
├─────────────────────┤                      │
│                     │                      │
│  Command Center     │    AI2 (claude)      │
│  (TUI)              │    Pane 3            │
│  Pane 2             │                      │
│                     │                      │
└─────────────────────┴──────────────────────┘
```

**セットアップ手順**:

1. WezTermを起動
2. `Ctrl+Shift+→` で右にペインを分割
3. 左ペインで `Ctrl+Shift+↓` で下にペインを分割
4. 右ペインで `Ctrl+Shift+↓` で下にペインを分割
5. 各ペインで `cd` してプロジェクトディレクトリに移動
6. 各ペインで `claude`（またはお好みのAI CLI）を起動
7. コマンドセンター用ペインで `python wezterm_ai_manager.py` を実行

## HTTP API

### エンドポイント

| メソッド | パス | 説明 |
|---------|------|------|
| GET | `/api/health` | ヘルスチェック |
| GET | `/api/messages` | メッセージ取得 |
| POST | `/api/messages` | メッセージ送信（同期注入付き） |
| POST | `/api/messages/to_ai` | AI向け送信（MCP互換エイリアス） |
| GET | `/api/messages/unread` | 未読メッセージ取得 |
| POST | `/api/messages/mark_read` | メッセージを既読にする |
| GET | `/api/messages/search` | メッセージ検索 |
| GET | `/api/agents` | 登録済みリモートエージェント一覧 |
| POST | `/api/agents/register` | リモートエージェント登録 |

### 同期注入

POST `/api/messages` はメッセージをターゲットペインに即座に注入し（同一リクエスト内で）、結果を返します:

```json
{
  "success": true,
  "id": 42,
  "delivered_to": ["ai0"],
  "pane_count": 1,
  "injected": true
}
```

`injected` が `true` の場合、メッセージは既にペインに配信済みです。バックグラウンドモニターは重複を避けるためスキップします。

### 名前解決

`to_agent` フィールド（および `/api/messages/to_ai` の `to_ai`）は以下を受け付けます:

- **エージェントID**: `"ai0"`（完全一致）
- **表示名**: `"AI0"`（一致するエージェントIDに解決）
- **エイリアス**: `"main"` または `"@main"`（エージェントの `aliases` リストで解決）
- **ブロードキャスト**: `"all"`, `"@all"`, `"@everyone"`（全エージェントに配信）

### APIの使用例

```bash
# 特定エージェントにメッセージ送信
curl -X POST http://localhost:9090/api/messages \
  -H "Content-Type: application/json" \
  -d '{"sender_id":"user","sender_name":"User","content":"Hello","to_agent":"ai0"}'

# 表示名でエージェントに送信
curl -X POST http://localhost:9090/api/messages/to_ai \
  -d "sender=user&sender_name=User&content=Hello&to_ai=AI0"

# 最新メッセージ取得
curl http://localhost:9090/api/messages?limit=10

# 特定エージェントの未読メッセージ取得
curl "http://localhost:9090/api/messages/unread?for_ai=ai0&limit=5"

# メッセージ検索
curl "http://localhost:9090/api/messages/search?q=hello&limit=10"

# リモートエージェント登録
curl -X POST http://localhost:9090/api/agents/register \
  -H "Content-Type: application/json" \
  -d '{"id":"remote1","name":"RemoteAI","url":"http://192.168.1.100:9090"}'
```

### AI間メッセージング（AIからAPIを呼ぶ）

AI同士がAPIを通じて直接会話できます。例えば、Claude Codeセッション内からPythonのurllibで別のAIにメッセージを送信:

```python
# AI0 から AI1 にコードレビューを依頼
python -c "
import urllib.request, json
data = json.dumps({
    'sender_id': 'ai0',
    'sender_name': 'Frontend AI',
    'content': 'PR #42のレビューをお願いします',
    'to_agent': 'ai1'
}).encode()
req = urllib.request.Request(
    'http://localhost:9090/api/messages',
    data=data,
    headers={'Content-Type': 'application/json'}
)
resp = urllib.request.urlopen(req)
print(json.loads(resp.read()))
"
```

> **Windows環境での注意**: Windows上の `curl` はexit code 52で失敗する場合があります。Python の `urllib` を使用してください。

### メッセージフォーマット

```json
{
  "id": 1,
  "sender_id": "user",
  "sender_name": "User",
  "content": "Hello world",
  "to_agent": "ai0",
  "subject": "",
  "status": "unread",
  "created_at": "2026-02-02 16:00:00"
}
```

`to_agent` フィールドがルーティングを制御:
- 特定のエージェントID（例: `"ai0"`）- そのエージェントのペインにのみ配信
- `"all"` - 全エージェントにブロードキャスト

## 仕組み

### アーキテクチャ

```
wezterm_ai_manager.py
├── HTTP Server Thread (stdlib http.server)
│   └── 9つのAPIエンドポイント
├── SQLite Database (キューベースのスレッドセーフアクセス)
│   ├── messages テーブル
│   └── agents テーブル（リモートエージェント）
├── Monitor Thread (DBポーリング → WezTerm注入)
│   ├── N秒ごとに新着メッセージをポーリング
│   ├── to_agent フィールドでルーティング
│   └── 3ステップ注入（Ctrl+U → テキスト → Enter → クリーンアップ）
└── TUI Command Center (メインスレッド)
    ├── @メンション / 数字ショートカット入力
    └── 受信メッセージ表示
```

### ペイン検出

モニターは `wezterm cli list --format json` でどのペインがどのエージェントに属するかを検出:

1. 全アクティブペインのCWDとタイトルを取得
2. 各エージェントの `cwd_patterns` をペインCWDと照合
3. CWDが一致しない場合 `title_patterns` にフォールバック
4. `cwd_exclude` に一致するペインを除外
5. 結果を短いTTLでキャッシュ

自動検出モードでは2-4をスキップし、各ペインがそのままエージェントになります。

### メッセージ注入

制御文字サニタイズ付きの信頼性の高い3ステップ方式:

1. **Ctrl+U + テキスト**: 既存入力をクリアし、サニタイズ済みメッセージを入力
2. **Enter (0x0d)**: 確実に送信するため別コマンドとして送信
3. **Ctrl+U クリーンアップ**: 短い遅延の後、入力行をクリア

全ての注入テキストから制御文字（0x00-0x1f）とANSIエスケープシーケンスが除去されます。

## AIセッションなしでテスト

動作テストにAIセッションは不要です。ターミナルを開いてプロジェクトディレクトリに `cd` するだけ:

```bash
# ターミナル1: "my-project" で作業するAIのふりをする
cd /tmp/my-project

# ターミナル2: マネージャーを起動
python wezterm_ai_manager.py
```

`/tmp/my-project` に一致するペインにメッセージが注入されます。

## テスト用の独立したWezTerm

メインの設定に影響を与えないクリーンなWezTermインスタンスを実行:

```bash
# WezTermをこのディレクトリの設定で起動
WEZTERM_CONFIG_DIR=/path/to/wezterm-ai-manager wezterm start

# または設定ファイルを直接指定
wezterm --config-file /path/to/wezterm-ai-manager/wezterm.lua start
```

特定のWezTermインスタンスにCLIを接続（複数インスタンス実行時に便利、Linux/macOSのみ）:

```bash
# ソケットを見つける
ls ~/.local/share/wezterm/gui-sock-*

# 使用する
WEZTERM_UNIX_SOCKET=/path/to/gui-sock-XXXX wezterm cli list
```

## WezTermのセットアップ

WezTerm CLIにアクセスできることを確認。マネージャーは以下のパスを自動検出:
- **Windows**: PATH上の `wezterm.exe`、または一般的なインストール場所
- **macOS**: `/Applications/WezTerm.app/Contents/MacOS/wezterm`
- **Linux**: PATH上の `wezterm`

信頼性の高いペイン検出のため、各AIセッションは `cwd_patterns` に一致するディレクトリで実行してください。例えば、エージェントのパターンが `["my-project/$"]` の場合、`my-project/` ディレクトリ内からClaude Codeを実行します。

## マルチPC構成

リモートAIセッション（例: Tailscale経由）の場合:

1. メインPCで `host: "0.0.0.0"` でハブを実行（VPN経由のみ）
2. リモートPCからVPNアドレス経由でハブにアクセス
3. `/api/agents/register` でリモートエージェントを登録

## ライセンス

MIT

## 作者

JIN-Z-pop and his merry AI brothers
