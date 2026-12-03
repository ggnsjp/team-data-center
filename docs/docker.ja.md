# アプリをコンテナで動かす

[English](docker.md)

このページは、アプリ（`app/streamlit_app.py`）を自分の計算機や借りたサーバーで動かす人に向けたものです。コンテナは、普段は小さな上限つきで常時動かし、デモのときだけ全力に切り替えられます。ポートを開けずにほかの人に見せることもできます。

イメージに入っているのは、コードと `uv.lock` のPythonパッケージだけです。次の4つは `.dockerignore` で外しています。

- 地図データ
- 計算結果
- キー
- ソルバーのライセンス

データはDockerのボリュームに置き、最初に一度だけ用意します。キーはコンテナを起動するときに渡します。

## 必要なもの

- Docker Engine と Compose v2.24以降。Linuxでは、rootlessのDockerかPodmanをおすすめします。通常のDockerのデーモンはrootで動き、`docker` グループの人は、その計算機でrootと同じことができてしまうからです。
- ディスク：イメージに約2 GB、データに1〜2 GB。
- データを用意するときはインターネットが必要です。OpenStreetMap（NominatimとOverpassのサーバー。READMEの使い方を参照）と、北海道電力ネットワークのエリアの需給実績を取りに行きます。

## 1. イメージを作る

```
docker compose build
```

イメージ名は `team-data-center:local` です。専用のユーザー（uid 10001）で動き、rootでは動きません。ソルバーはHiGHSで、1回の計算に2スレッドを使います。`HEATX_EXTRAS=gurobi` をつけると、任意のGurobiのパッケージも入ります（第6節）。

## 2. データを用意する（一度だけ）

ページが使うのは、READMEの使い方にある地図データ、書き出し、実験の結果です。ボリューム（`cache`、`raw`、`out`、`results`）に入れる方法は2つあります。

**コンテナの中で作る場合。** 大きな計算機で約30分かかり、地図データとエリアの需給実績をダウンロードします。`tools` サービスにはCPUの上限がなく、ポートも開けません。

```
docker compose run --rm --entrypoint sh tools deploy/prepare-data.sh
```

1つの手順だけを動かすこともできます。たとえば `docker compose run --rm tools scripts/export_siting.py` です。

すでにデータのあるホストで3D地図のページだけを用意するには、2つの手順で足ります。`docker compose run --rm tools scripts/export_heat_network_v2.py` のあと `docker compose run --rm tools scripts/export_map.py` です（国土地理院の建物の形を最初に一度だけ `cache` ボリュームへダウンロードし（1〜2分）、`out/map/index.html` を書き出します）。データはページを開き直せば反映されます。作り直しや再起動が要るのは、新しいページのコードを入れるときだけです。

**すでにデータのあるチェックアウトから写す場合。** そのチェックアウトの中で次を実行します。

```
docker compose run --rm \
  -v "$PWD/data/cache:/src/cache:ro" -v "$PWD/data/raw:/src/raw:ro" \
  -v "$PWD/out:/src/out:ro" -v "$PWD/results:/src/results:ro" \
  --entrypoint sh tools -c 'cp -r /src/cache/. data/cache/ && cp -r /src/raw/. data/raw/ && cp -r /src/out/. out/ && cp -r /src/results/. results/'
```

## 3. 常時動かす

```
docker compose up -d
```

ページは http://127.0.0.1:8501 で開けます。**開けるのはその計算機からだけです。** `compose.yaml` の設定は次のとおりです。

| 設定 | 値 | 理由 |
|---|---|---|
| ポート | `127.0.0.1:8501` | ネットワークからは届きません。ほかの人にはトンネルかVPN経由で見せます（第5節） |
| CPU | 2 CPU分（`cpus: "2"`）、HiGHSは2スレッド（`DCOPT_THREADS=2`） | 計算機のほかの仕事に、残りのCPUを残します。待っているだけのアプリはCPUをほとんど使わず、動くのは誰かが計算したときだけです |
| メモリ | 4 GB（`mem_limit`）、プロセスは512まで | すべてのページを一度開くと、アプリは約1.3〜2 GBを使います |
| ファイル | 読み取り専用。書けるのはデータのボリュームと、メモリ上の `/tmp` だけ | 不具合や攻撃があっても、コードは書き換えられません |
| 権限 | 専用のユーザー、Linuxの特権はすべて外し、`no-new-privileges` | コンテナの中の何者もrootになれません |
| 再起動 | `unless-stopped` | 落ちても、計算機を再起動しても戻ります |
| ログ | 10 MBのファイル3つまで | 常時動かしてもディスクを埋めません |
| ブラウザ | 開発者メニューなし、エラーの詳細なし、アップロードなし、XSRFとCORSの保護あり（`deploy/run_app.py`） | 見る人には一般的なエラーの文だけが出ます。詳細は `docker compose logs` に出ます |

解いた計画は `cache` ボリューム（`data/cache/warm_ishikari_plans`）に残ります。一度解いた設定は、再起動のあとでもすぐ開けます。

**質問欄**（Warm Ishikariのページ）には、言語モデルのキーが要ります（`LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`。READMEの「Live simulation」）。キーがなければ、欄の代わりに案内が出ます。キーはリポジトリの外のファイルに書き、自分だけが読めるようにします（`chmod 600`）。起動するときに、そのファイルを指定します。

```
HEATX_ENV_FILE=$HOME/.config/heatx/keys.env docker compose up -d
```

キーはコンテナの環境変数にだけ入ります。イメージにもリポジトリにもログにも入りません。使える金額の上限をつけたキーを使ってください。

## 4. デモのときは全力に、終わったら元に

```
docker compose -f compose.yaml -f compose.demo.yaml up -d     # すべてのCPU、すべてのスレッド、16 GB
docker compose up -d                                          # 小さな上限に戻す
```

コンテナは数秒で再起動し、計画はボリュームに残ります。HiGHSには時間の制限があるので、2スレッドで解いた計画は、全スレッドで解いたものとわずかに違うことがあります。公表の表は保存した結果から出すので変わりません。

## 5. ほかの人に見せる

- **ポートをネットワークに開けない。** `127.0.0.1:8501` を `8501` に変えないでください。計算機の側では何も開けずに済む方法が2つあります。
  - 計算機から外向きにつなぐトンネル（Cloudflare Tunnelなど）
  - VPN（Tailscaleなど）
- **公開するホスト名を指定する。** トンネルで使うホスト名を `HEATX_PUBLIC_HOSTS` に入れます。たとえば `HEATX_PUBLIC_HOSTS=heatx.example.org docker compose up -d` です。StreamlitはWebSocketを、その名前とlocalhostからだけ受けつけます。入れないと、トンネル経由で開いたページが読み込み中の画面のまま止まります（WebSocketが403で断られるためです）。
- **見せる相手を決める。**
  - チームの方だけなら、Cloudflare AccessかTailscaleのアクセスの規則で、前にログインを置きます。
  - 誰でも見られる形は、デモ中など必要な間だけにし、終わったらトンネルを閉じます。
  - 誰でも見られるページの質問欄には回数の制限がないので、アドレスを知る人なら誰でもキーの枠を使えてしまいます。`HEATX_ENV_FILE` なしで起動して質問欄を出さないか、上限の小さいキーを使います。
- **コンテナをほかの機器から離す。** あなたのほかの機器と同じVPN（たとえばTailscale）に入っている計算機では、コンテナもほかのプログラムと同じように、それらの機器に届いてしまいます。VPNのアクセスの規則で届かないようにします。

## 6. Gurobi（任意）

テーマ1のモデルv2と、再エネの一致のページは、HiGHSの代わりにGurobiを使えます。ほかのページは、いつもscipyを通してHiGHSを使います。

```
HEATX_EXTRAS=gurobi docker compose build
GRB_LICENSE_FILE_HOST=/etc/heatx/gurobi.lic docker compose -f compose.yaml -f compose.gurobi.yaml up -d
```

使う前に、次の4点を確かめてください。

- **ライセンスの条件。** ほかの人が使うアプリの裏で動かすことが認められているか。
- **1つしか同時に使えないライセンス。** 計算機の上で同時に1つしか使えず、同じプロセスの2つ目さえ断るものがあります。その場合、アプリはあなたのGurobiの計算とも、同時に計算した2人の見る人とも、取り合いになります。
- **スレッドの上限。** ライセンスによってはスレッド数に上限があります（試したものの1つは8まででした）。
- **公表の数字はHiGHSで出したものです。** Gurobiで解き直すと、計画がわずかに違うことがあります。アプリには、使ったソルバーの名前が出ます。

ライセンスのファイルは読み取り専用でつなぎます。コンテナのユーザーが読めるようにしておく必要があり、たとえば `sudo install -m 0440 -o root -g 10001 ~/gurobi.lic /etc/heatx/gurobi.lic` とします。ほかの人が開ける常時稼働のアプリには、HiGHSのほうが安全です。サーバーにライセンスの秘密情報を置かずに済み、数字も公表のものとそろいます。

## 7. 更新、停止、削除

```
git pull && docker compose build && docker compose up -d      # 新しいコードにする。データのボリュームは残る
docker compose down                                           # 止める。データは残る
docker compose down -v                                        # 止めて、データのボリュームも消す
```

コードが変わらなくても、ときどきイメージを作り直してください。土台のイメージのセキュリティ更新が入ります。

## 8. 常時稼働の点検表

- [ ] アプリは管理者の権限を持たないユーザーで動いている（rootlessのDockerかPodman、または `docker` グループに入っていないユーザー）。
- [ ] ポートは `127.0.0.1` だけで、ほかの人はログインつきのトンネルかVPNから来る。
- [ ] イメージにもリポジトリにも、キーやライセンスがない。言語モデルのキーは権限600のファイルにあり、金額の上限がついている。または質問欄を止めている。
- [ ] ソルバーはHiGHS。Gurobiを使うなら、そのライセンスがこの使い方を認めている（第6節）。
- [ ] OSのセキュリティ更新が入り、イメージもときどき作り直している。
- [ ] VPNのアクセスの規則で、コンテナからほかの機器に届かない。
- [ ] 誰でも見られる公開は、必要な間だけ開けて、終わったら閉じる。

## うまく動かないとき

- **トンネル経由のページが読み込み中のまま。** `HEATX_PUBLIC_HOSTS` にそのホスト名が入っていません（第5節）。
- **ページに「データがない」と出る。** データを用意してください（第2節）。ページごとに必要なものは app/README.md にあります。
- **動いているか確かめる。** `docker compose ps` を見ます。ページが答えると「healthy」と出ます。`docker compose logs app` も見てください。
