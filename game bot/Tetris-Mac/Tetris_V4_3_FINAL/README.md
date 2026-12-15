# 俄羅斯方塊 Mac V4.3

**正式入口為 `tetris_mac_v4_3.py`。** 其餘 Python 檔都是必要模組，請保持在同一層。本作修改自課程範例，以 macOS Quartz 擷取畫面及送鍵。

1. 將 ZIP 解壓縮至桌面。沿用 Conda 的 `iem_python` 環境及 `requirements.txt` 所列套件。終端機或 VS Code 需有螢幕錄製和輔助使用權限。
2. 用 Chrome 開啟 https://play.tetris.com/ ，保持主螢幕 1440 × 900、原視窗位置與縮放。停在 PLAY 畫面，先不要開局。
3. 每局在終端機執行以下指令。

```sh
cd "$HOME/Desktop/Tetris_V4_3_FINAL" && conda run --no-capture-output -n iem_python python -B tetris_mac_v4_3.py --play
```

4. 等終端機提示後切回 Chrome，在 PLAY 畫面停留至少一秒，再按 PLAY 開新局並保持遊戲焦點。核對首塊及三個 NEXT 後開始計時。滿 120 秒仍繼續遊玩，由老師記錄網站分數。

**急停**　滑鼠移到主螢幕任一角落、按住 Esc，或在終端機按 Ctrl+C。停止送鍵後網站可能繼續運行。

<details>
<summary>課程程式 MIT 授權</summary>

MIT License

Copyright (c) 2026 fi

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

</details>
