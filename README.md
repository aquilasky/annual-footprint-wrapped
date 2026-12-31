# 🗺️ 年度足迹报告 & 一图流生成工具包

把「一生足迹（StepOfMyWorld）」或「世界迷雾」等 App 导出的全年 `.gpx` 文件，一键生成：
1. **单文件交互式年度报告网页（`.html`）**：支持街道级缩放、按月筛选、热力图、高德自动纠偏、365 天旅居日历、多维图表和跨城时间线。
2. **2× 超清竖版一图流海报（`.png`）**：无交互按钮、无冗余说明，直接发朋友圈 / 小红书 / 个人收藏。

---

## 📸 效果预览（基于虚构示例数据生成）

### 交互式年度报告网页
![交互式年度报告预览](assets/demo-web.png)

### 2× 超清竖版一图流海报
<p align="center">
  <img src="assets/demo-poster.png" alt="一图流海报预览" width="520" />
</p>

---

## 📦 环境要求
- **Python 3.8+**（macOS 通常自带；Windows 可在微软商店或官网安装 Python 3）
- **生成交互网页**：零第三方依赖，纯标准库直接运行
- **自动导出 PNG 一图流**：电脑已安装 **Google Chrome** 或 **Microsoft Edge** 即可自动渲染（可选安装 `pip install pillow` 以自动裁剪边缘留白）

---

## 🚀 三步快速上手

### 第一步：导出 GPX 文件
打开「一生足迹」App → **我的 / 设置 → 导出数据 → 选择全年日期（如 2026.01.01 - 2026.12.31）→ 导出 GPX**，发送到电脑。

### 第二步：一键生成
- **macOS 用户**：
  - 方式 1（最简单）：双击 `run_mac.command`，把 `.gpx` 文件直接拖进终端窗口按回车。
  - 方式 2（命令行）：
    ```bash
    python3 generate.py /你的路径/2026.01.01-2026.12.31.gpx
    ```
- **Windows 用户**：
  - 方式 1（最简单）：直接把 `.gpx` 文件**拖拽到 `run_win.bat` 图标上**松手即可。
  - 方式 2（命令行）：
    ```bat
    python generate.py C:\你的路径\2026.01.01-2026.12.31.gpx
    ```

### 第三步：查看成果
默认会在 GPX 文件同级目录生成 `footprint_output/` 文件夹，包含：
- `2026-年度足迹报告.html`（双击用浏览器打开交互）
- `2026-年度足迹一图流.png`（超清长图海报）

> 首次运行会自动调用免费的 OpenStreetMap 逆地理编码还原省市名称（按停留城市数约需 15–40 秒），结果会缓存在 `geocode_cache.json`，后续重复生成秒出。

---

## ⚙️ 常用进阶参数

```bash
# 生成隐私脱敏分享版（隐藏街道级轨迹与热力图，仅保留城市与跨城航线）
python3 generate.py your.gpx --privacy

# 自定义标题与年份
python3 generate.py your.gpx --year 2026 --title "我的 2026 环球足迹"

# 指定输出目录
python3 generate.py your.gpx -o ./my_report

# 仅生成交互网页（不渲染 PNG）
python3 generate.py your.gpx --no-poster

# 调整时区（默认东八区 +8；如美西可用 --tz -8）
python3 generate.py your.gpx --tz 8
```

---

## 🎨 自定义样式与模板
- 交互网页模板：`templates/report_template.html`
- 一图流海报模板：`templates/poster_template.html`

两份模板均为标准 HTML/CSS/JS，可直接修改配色变量（`:root` 里的 `--bg`、`--cyan`、`--amber` 等）或排版结构后重新运行 `generate.py` 生效。
