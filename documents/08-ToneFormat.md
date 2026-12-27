# 08 トーン JSON の形式

RetroSoundMaster と RetroMusicMaster で共通に使う基本波形情報（トーン JSON）の形式は確定（R06・R07、D13a・D14d）。決定の理由は [仕様決定項目](03-Decisions.md) に示す。項目と範囲を機械で検証するための定義は [retro_tone.schema.json](../packages/retro_synth/src/retro_synth/schema/retro_tone.schema.json) とし、両ツールで同じものを使う。

## ファイル全体の規則

- 1ファイルに1つのトーンを書く。拡張子は `.rtone.json` とし、文字コードは UTF-8（BOM なし）、改行は LF とする。
- 初期値の項目も省略せず、すべての値を書き出す。
- 未知の項目と、対応していない新しい版はエラーとする。項目を増やす場合は版を上げる。
- 版は編集ファイルの版とは別に数える。

## 項目定義

| 項目 | 内容 |
| --- | --- |
| `format` | 常に `"retro_tone"` |
| `version` | 形式の版。現在は2。版2では `memo` を加えた |
| `name` | 表示用の名前。日本語も使える。改行などの制御文字は使えず、空にもできない |
| `memo` | 表示用の説明。日本語と改行も使える。なければ空の文字列 |
| `reference` | 音高の基準。常に `note` が `"A4"`、`frequency` が440 |
| `pitch_mode` | 音高の有無。次節に示す |
| `tone` | トーンの設定 |

`tone` の項目名、単位、範囲は、[編集ファイルの形式](04-EditFormat.md) のトーンと同じとする。例外は次のとおり。

- `name` と `memo` は `tone` の中に含めず、ファイル全体の項目として書く。`name` を付けていないトーンでは、トーン ID を `name` に書く。
- PCM 音源では、`root_pitch` の代わりに `a4_speed` を書く。
- `end` など、編集ファイルで省略した値も、実際に使う値を書く。

次の情報は含めない。音の高さ、長さ、強さは RetroMusicMaster の演奏情報で決まる。

- 発音区間の音程、長さ、音量、変化曲線と、音源固有の項目の置き換え
- チャンネルと音色全体の音量

### 音高の有無

`pitch_mode` はトーンの設定から自動で決める。

| 値 | 意味 | 該当するトーン |
| --- | --- | --- |
| `pitched` | 音階で演奏できる | 下記以外 |
| `unpitched` | 音階がない | 矩形波の音量が0の PSG・SSG、全オペレーターが固定の周波数の FM |
| `unknown` | 元の音高が不明 | `root_pitch` が `null` の PCM |

### A4 の基準

- PSG・SSG、FM、波形メモリ、加算合成のトーンは音高に依存しないため、値を変えずに書き出す。演奏時の周波数は、A4 を 440 Hz とする十二平均律で RetroMusicMaster が与える。
- ノイズの細かさと FM の固定の周波数は、演奏する音高によって変えない。
- PCM の `a4_speed` は、A4 を鳴らすときの再生速度の倍率とする。`440 ÷ 元の音高の周波数` で求め、小数8桁までとする。元の音高が A3（220 Hz）なら2になる。サンプル自体は加工しない。
- 元の音高が不明な PCM は `a4_speed` を1とし、書き出し時に警告する。
- 編集ファイル、試聴音、ゲーム用音声には影響しない。

### 名前と説明の扱い

- `name` と `memo` は表示だけに使い、参照には使わない。RetroMusicMaster での音色 ID はファイル名から決め、同じ音かどうかは `tone` で見分ける。
- 版1のファイルも読める。版1の `name` はトーン ID と同じ値で、`.` を含まない。

## 値の意味

同じ音になるように、次の規則を両ツールで共通とする。詳細は基本仕様の [値の単位と範囲](02-Specification.md) に示す。

- 音量とエンベロープの値は0〜1とし、実際の振幅はその2乗とする。加算合成の倍音の `level` だけは、振幅の比をそのまま表す。
- FM の変調側の出力とフィードバックの強さは、1を変調指数の約12.6（4π）とし、途中の値は2乗の規則に従う。
- ノイズは上と下の2つの値で作り、短周期は93回の更新ごとに繰り返す。
- 1つのトーンの出力が振幅1を超える場合は、トーンの設定から決まる固定の倍率で1以内に抑える。
- エンベロープの `release`（`dx7` では4段階目）は、音符が終わった時点の値から始める。

## 書き出し時の警告

次の場合は、書き出しを成功とし、警告を返す。

| `code` | 条件 |
| --- | --- |
| `unknown_pitch` | 元の音高が不明な PCM |
| `segment_override_excluded` | トーンを使う発音区間が、矩形波の幅や変調の深さなどの音源固有の項目を置き換えている。その変化は JSON に含まれない |

## 検証

RetroSoundMaster は、書き出す内容を保存前に検証する。JSON Schema では表せない次の規則も確かめる。

- 再生範囲とループの範囲は、開始が終了より前で、サンプルの長さに収まる。
- `sample` のデータ量がビット深度に合い、長さが10秒以内である。
- `pitch_mode` がトーンの設定と一致する。

## 記述例

### PSG・SSG

```json
{
	"format": "retro_tone",
	"version": 1,
	"name": "lead",
	"reference": { "note": "A4", "frequency": 440 },
	"pitch_mode": "pitched",
	"tone": {
		"source": "psg",
		"volume": 1,
		"envelope": { "attack": 0, "decay": 0, "sustain": 1, "release": 0.05 },
		"vibrato": { "rate": 6, "depth": 0, "delay": 0, "shape": "sine" },
		"tremolo": { "rate": 6, "depth": 0, "delay": 0, "shape": "sine" },
		"duty": 25,
		"square_volume": 1,
		"noise_type": "normal",
		"noise_rate": 8000,
		"noise_volume": 0,
		"noise_seed": 1
	}
}
```

### PCM（元の音高が A3 の場合）

`data` は短い例を示す。

```json
{
	"format": "retro_tone",
	"version": 1,
	"name": "voice",
	"reference": { "note": "A4", "frequency": 440 },
	"pitch_mode": "pitched",
	"tone": {
		"source": "pcm",
		"volume": 1,
		"envelope": { "attack": 0, "decay": 0, "sustain": 1, "release": 0 },
		"vibrato": { "rate": 6, "depth": 0, "delay": 0, "shape": "sine" },
		"tremolo": { "rate": 6, "depth": 0, "delay": 0, "shape": "sine" },
		"sample": { "rate": 8000, "bits": 16, "data": "AAAAQAAAAMAAAABAAAAAwA==" },
		"start": 0,
		"end": 0.001,
		"reverse": false,
		"loop": null,
		"a4_speed": 2
	}
}
```

## 初版の対象外

- 1ファイルへの複数のトーンの書き出し
- トーン JSON を RetroSoundMaster へ読み込む機能
- 96音分の波形や音声の書き出し。RetroMusicMaster が担当する
