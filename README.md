# youtuber-game-tracker

のばまん・ポッキー・キヨ・兄者弟者・レトルト・牛沢の新しい動画と、Steamのゲームの同時プレイ人数を1時間ごとに記録します（GitHub Actionsで自動、無料枠内）。

- `data/videos.json` … 見つけた動画と、タイトルから推定したSteamのゲーム（appid）
- `data/views/YYYY-MM.csv` … 各動画の再生数（1時間ごと）
- `data/players/YYYY-MM-DD.csv` … ゲームごとの同時プレイ人数（1行1ゲーム、h00〜h23はUTCの時刻）
- `data/pool.json` … 見張っているゲーム（紹介済み＝covered、ほかはSteamの新作人気・日本の売上上位から毎日更新）

チャンネルの追加やゲームの手動指定は `config.json` で行います。
