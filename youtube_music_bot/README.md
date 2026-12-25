# YouTube Music Discord Bot

YouTube動画・再生リストをキューに追加し、順番に再生するDiscord Botです。
操作用Bot 1体と再生用Bot複数体を、1つのPythonプロセスで管理します。

## 動作方式

- 操作用Botがスラッシュコマンドを受け付けます。
- 再生用Botは、同一サーバー内でそれぞれ別のボイスチャンネルを担当できます。
- 1つの再生用Botは、同一サーバー内では同時に1つのボイスチャンネルを担当します。
- 再生用Botを増やすと、同一サーバー内の同時再生数を増やせます。
- 各チャンネルのキューは独立しています。
- 再生リストは最大 `MAX_PLAYLIST_ITEMS` 曲まで追加します。

## 必要なもの

- Python 3.12以上（Docker利用時は不要）
- FFmpeg
- Node.js（yt-dlpのYouTube JavaScript対応用）
- Discordアプリケーション：操作用1つ、再生用を必要数
- Renderの常時稼働Web Service相当のプラン

## Discord側の準備

1. Discord Developer Portalで操作用アプリを1つ作成します。
2. 再生用アプリを必要な数だけ作成します。
3. 各アプリのBotをサーバーに招待します。
4. Botには少なくとも View Channels / Send Messages / Connect / Speak の権限を付与します。
5. 操作用Botには Use Application Commands も付与します。
6. Bot TokenはGitHubに絶対にコミットせず、Renderの環境変数に登録します。

各Botを招待する際は、OAuth2 URL Generatorで `bot` と `applications.commands` を選び、必要な権限を付けてください。再生用Botにはスラッシュコマンドは不要です。

## 環境変数

`.env.example` を参考に設定します。

- `CONTROL_BOT_TOKEN`: 操作用BotのToken
- `PLAYER_BOT_TOKENS`: 再生用Bot Tokenをカンマ区切りで指定
- `MAX_PLAYLIST_ITEMS`: 再生リストから一度に追加する最大曲数
- `MAX_QUEUE_ITEMS`: チャンネルごとの待機キュー上限
- `AUDIO_BITRATE`: Opusエンコード目標ビットレート（kbps）
- `IDLE_DISCONNECT_SECONDS`: キューが空になってから退出するまでの秒数

例：
`PLAYER_BOT_TOKENS=tokenA,tokenB,tokenC`

Tokenにカンマが含まれることは通常ありません。余分な空白は無視します。

## ローカル起動

```bash
python -m venv .venv
# Windows
.venv\\Scripts\\activate
# macOS/Linux
source .venv/bin/activate

pip install -r requirements.txt
# .envの値を環境変数として設定してから
python main.py
```

## Renderへのデプロイ

1. このフォルダをGitHubリポジトリにPushします。
2. RenderでBlueprintまたはDocker Web Serviceとしてリポジトリを接続します。
3. `CONTROL_BOT_TOKEN` と `PLAYER_BOT_TOKENS` をSecretとして登録します。
4. Web Serviceを起動します。
5. `https://<RenderのURL>/health` が `{"status":"ok",...}` を返すことを確認します。
6. UptimeRobotで `/health` を監視します。

音声接続を使うため、Renderの無料スリープ前提ではなく、常時稼働できるプランを利用してください。UptimeRobotはヘルスチェック用であり、無料プランのスリープ回避を保証するものではありません。

## コマンド

- `/play URL`
- `/queue`
- `/nowplaying`
- `/skip`
- `/pause`
- `/resume`
- `/stop`
- `/remove position`
- `/leave`

コマンドは操作用Botに対して実行します。実行者が参加しているボイスチャンネルを対象にします。

## 音質について

`AUDIO_BITRATE=256` はFFmpegのOpusエンコード目標値です。Discordのチャンネルビットレート設定や、YouTube側の元音源・配信形式により実際の品質は変わります。元音源が低品質でも256kbpsに設定することで音質が向上するわけではありません。サーバーのボイスチャンネル自体も許容範囲内のビットレートに設定してください。

## 注意事項・制限

- YouTubeの利用規約、著作権、権利者の許諾に従って利用してください。再生するコンテンツについて必要な権利・許可を確認してください。
- YouTube側の仕様変更によりyt-dlpの更新が必要になる場合があります。
- 再生リストは初期設定で最大50曲、キューは最大100曲です。
- この初期版ではキューの永続化、Web管理画面、権限別操作制限、音量調整、ループ・シャッフルは未実装です。
- まずテスト用サーバーで動作確認してください。
- Tokenを漏えいした場合はDeveloper Portalで直ちに再発行してください。
