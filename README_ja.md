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

### TUIモード（デフォルト）

```
$ python wezterm_ai_manager.py

==================================================
  WezTerm AI Manager v1.0.0
==================================================
  Server: http://127.0.0.1:9090
  Monitor: every 5s

> @ai0 最新データを確認して        # 特定エージェントに送信
> 1 コマンドセンターからこんにちは   # 数字ショートカット
> /status                            # エージェント/ペイン状態表示
> /messages 10                       # 最新10件のメッセージ表示
> /search キーワード                 # メッセージ検索
> /help                              # ヘルプ表示
> /exit                              # 終了
```

### ヘッドレスモード

```bash
python wezterm_ai_manager.py --headless
```

TUIなしでHTTPサーバー + モニターを実行。バックグラウンドサービスに最適。

### CLIオプション

| フラグ | 説明 |
|--------|------|
| `--config PATH` | 設定ファイルパス（デフォルト: `config.json`） |
| `--port PORT` | HTTPポートを上書き |
| `--headless` | TUIなしで実行 |
| `--no-monitor` | WezTerm注入モニターを無効化 |
| `--init-config` | デフォルト `config.json` を生成して終了 |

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

## WezTermメニュー統合

`wezterm.lua` をWezTerm設定ディレクトリにコピー（または `WEZTERM_CONFIG_DIR` でこのディレクトリを指定）。**右クリック**または**Ctrl+Shift+Space**で管理パネルにアクセスできます:

| メニュー | アクション |
|---------|-----------|
| **Command Center** | TUI起動 / ヘッドレス起動 / サーバー停止 |
| **Session Save** | ペインレイアウト表示 / 全ペイン保存 / 個別ペイン保存 |
| **Help** | クイックスタート / キーボードショートカット / コマンドセンター使い方 / APIガイド |

### セッション保存

セッション保存機能（`wezterm_sessions_save.py`）はペインのテキスト内容をタイムスタンプ付きファイルに保存:

```bash
# 全ペインを保存（メニューから、または手動）
python wezterm_sessions_save.py --wezterm-path wezterm --base-dir .

# 特定ペインを保存
python wezterm_sessions_save.py --wezterm-path wezterm --base-dir . --pane-id 5
```

出力先: `wezterm_sessions/<timestamp>/pane_<id>_<name>.txt`

### キーボードショートカット

| キー | アクション |
|------|-----------|
| `Ctrl+Shift+Space` | 管理パネルを開く |
| `Ctrl+Shift+Right` | ペインを右に分割 |
| `Ctrl+Shift+Down` | ペインを下に分割 |
| `Ctrl+Shift+W` | ペインを閉じる |
| `Alt+矢印` | ペイン間を移動 |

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

特定のWezTermインスタンスにCLIを接続（複数インスタンス実行時に便利）:

```bash
# ソケットを見つける (Linux/macOS)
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
