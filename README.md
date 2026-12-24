# RetroSoundMaster

レトロ風ゲームの効果音を作るツールです。AI がコマンドで音を作り、人間が画面で聴きながら直します。できた音は WAV、Ogg に書き出せるため、ゲームエンジンを選ばずに使えます。

音は、ファミコン風の矩形波やノイズ、レトロ PC 風の FM など、[8 種類の音源](#音源)で合成します。[RetroMusicMaster](#bgm-用の音色を作る)（レトロ風のゲーム音楽を作るツール）で使う、BGM 用の音色も作れます。

図と試聴のある[マニュアル](https://ds-public.github.io/RetroSoundMaster/Manual/)と[更新履歴](https://ds-public.github.io/RetroSoundMaster/ReleaseNote/)は、ブラウザで読めます。導入した後は、画面の「ヘルプ」からも開けます。手元のファイルは `Manual/index.html` と `ReleaseNote/index.html` です。

## 導入

必要なものは、Windows 11、Python 3.12 以上、インターネット接続です。

1. [Python](https://www.python.org/) を導入し、PATH に登録します。
2. このフォルダの `setup.bat` をダブルクリックします。このフォルダの中だけに、必要なライブラリを導入します。
3. PowerShell でこのフォルダを開き、版が表示されることを確かめます。

```powershell
.\rsm.bat --version
```

Python を更新した場合と、フォルダを別の場所へ移した場合は、`setup.bat` をもう一度実行してください。

## 例の音を聴く

`rsm-gui.bat` をダブルクリックし、「開く」から `Samples\treasure.rsm.json` を選びます。編集ファイルを `rsm-gui.bat` へドラッグしても開けます。Shift＋Space キーで、全体を再生します。

`Samples` には、宝箱、アイテム取得、ジャンプ、着地、警報、爆発の 11 個の例があり、すべて AI が作りました。例を残したまま直す場合は、「ファイル」の「別名で保存」を先に選んでください。

## AI に音を作ってもらう

コマンドを実行できる AI に、次のように頼みます。ツール自体に AI は入っていません。作り方は、AI が `rsm info` で調べます。

> 「（このフォルダの場所）\rsm.bat」を使って、アイテム取得音を作ってください。最初に `rsm.bat info` を実行して、使い方を調べてください。短く、2 段階で音程が上がる明るい音にして、「（保存したい場所）\pickup.rsm.json」に作り、終わったら `rsm.bat gui` で画面を開いてください。

- 用途、長さ、音程の動き、明るさ、参考にしたい機種の雰囲気を伝えると、意図に近い音になります。
- AI は音を聴けず、分析した数値で確かめています。最後は人間が聴いて判断してください。
- 画面を開いたまま、AI に続きを頼めます。画面で直した後は、保存してから頼んでください。
- AI の作業中は、画面が暗くなって操作できません。作業が終わると元に戻ります。すぐに操作したいときは「強制解除」を押してください。
- 保存していない変更がある間に AI が作業を始めようとすると、「保存して始める」「保存せずに始める」「始めさせない」から選べます。

## 画面で直す

効果音は、「いつ、どの高さで、どの音色を鳴らすか」を表す発音区間を、時間軸に並べて作ります。最初から画面だけで作ることもできます。

| したいこと | 操作 |
| --- | --- |
| 選んだ区間を聴く、止める | Space キー |
| 全体を聴く | Shift＋Space キー |
| 区間を増やす | 時間軸の空いた場所をダブルクリック |
| 鳴る時刻、長さを変える | 区間をドラッグ、端をドラッグ |
| 音程、音量などの動きを変える | 左下の変化曲線で種類を選び、点をドラッグ |
| 音色を変える | 右下の「音色の設定」 |
| 直す前の音と聴き比べる | C キー |
| 元に戻す、やり直す | Ctrl＋Z、Ctrl＋Y |

詳しい操作は [画面で音を直す](https://ds-public.github.io/RetroSoundMaster/Manual/gui.html) に示します。

## 音源

| 音源 | 音の特徴 |
| --- | --- |
| PSG・SSG | 矩形波とノイズ。ファミコン風 |
| OPL・OPL2 風 FM | 2 オペレーターの FM |
| OPL3 風 FM | 2 または 4 オペレーターの FM |
| OPN・OPM 風 FM | 4 オペレーターの FM |
| DX7 風 FM | 6 オペレーターの FM |
| 波形メモリ | 短い波形の繰り返し |
| 加算合成 | 倍音の重ね合わせ |
| PCM | 録音した音。10 秒以内の WAV を取り込む |

聴いたときの特徴を似せたもので、実機の忠実な再現ではありません。

## 書き出す

画面の「ファイル」の「音声を書き出し」で、形式と保存先を選びます。コマンドでも書き出せます。

```powershell
.\rsm.bat render Samples\treasure.rsm.json --output treasure.wav
```

迷ったら WAV を選んでください。ゲームに入れるのは、書き出した音声だけで構いません。編集ファイル（`.rsm.json`）は、後で直すために手元に残します。

### BGM 用の音色を作る

RetroMusicMaster で使う音色は、画面の「ファイル」の「音色を書き出し」か、次のコマンドで書き出します。

```powershell
.\rsm.bat export-tone Samples\treasure.rsm.json --tone bell --output bell.rtone.json
```

すぐに使える BGM 用の音色は、`preset_tones` に入れてあります。AI に音色作りを頼む場合は、[AI 向け音色作成マニュアル](documents/14-ToneManualForAI.md) を先に読んでもらってください。

## 困ったとき

導入に失敗する、音が出ない、Ogg を選べないなどの対処は、[困ったとき](https://ds-public.github.io/RetroSoundMaster/Manual/trouble.html) に示します。

## 開発する人へ

要件と仕様は [documents](documents/README.md) にあります。次のコマンドで、開発用のライブラリの導入と試験ができます。

```powershell
.\setup.bat --dev
```

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## ライセンス

このソフトウェアは [MIT ライセンス](LICENSE.txt)（[日本語の参考訳](LICENSE.ja.txt)）で公開しています。

Copyright (c) 2026 DS-Works
