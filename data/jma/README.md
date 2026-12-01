# JMA observations, Sapporo (station 47412)

- `sapporo_47412_daily_YYYY.csv`, 1976–2025: one CSV per year with daily observations for Sapporo, fetched from the Japan Meteorological Agency's past-weather pages by `dcopt.heat.weather` and converted to tidy CSV. A missing or unreadable year is downloaded again on demand.
- `sapporo_47412_hourly_YYYY.csv`, 2016–2025: the hourly observations of the same station for January–March and November–December of each year (temperature, precipitation, snowfall, wind speed, global radiation), fetched by `dcopt.heat.hourly` for the design-hour sizing of model v3 (`dcopt.heat.design`). Hour h is JMA's label (the observation at h:00, totals over the hour before it). `--` is JMA's mark for none; an empty cell was not observed (radiation at night).

They are committed so that a fresh clone runs without downloading.

**Source and terms.** These files are not covered by the repository's MIT license. JMA allows its website content to be used under conditions that conform to the Public Data Terms of Use, version 1.0 (公共データ利用規約（第1.0版）), which require the source to be credited and any processing to be stated: https://www.jma.go.jp/jma/kishou/info/coment.html

- 出典：気象庁ホームページ（https://www.data.jma.go.jp/obd/stats/etrn/）
- 気象庁「過去の気象データ検索　日ごとの値（札幌）」（https://www.data.jma.go.jp/obd/stats/etrn/view/daily_s1.php?prec_no=14&block_no=47412）を加工して作成（日別の表を年ごとのCSVに変換。値は変更していません。欠けた日は読み込み時に補います）。
- 気象庁「過去の気象データ検索　1時間ごとの値（札幌）」（https://www.data.jma.go.jp/obd/stats/etrn/view/hourly_s1.php?prec_no=14&block_no=47412）を加工して作成（1〜3月と11〜12月の時別の表を年ごとのCSVに変換。値は変更していません。品質記号は除き、欠けた気温は読み込み時に前後から補います）。
- Source: Japan Meteorological Agency website. Processed by Team Data Center: the daily tables were converted to one CSV per year; values are unchanged, and the loader fills a missing day when it reads them. The hourly tables of January–March and November–December were converted the same way; quality marks are dropped, and the loader fills a missing temperature from the hours around it.
