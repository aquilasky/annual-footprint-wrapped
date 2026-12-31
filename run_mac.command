#!/bin/bash
cd "$(dirname "$0")"
echo "=========================================="
echo "   年度足迹报告 & 一图流生成工具 (macOS)"
echo "=========================================="
echo ""
read -r -p "请把 .gpx 文件拖入此窗口后按回车: " GPX_PATH
# Strip surrounding quotes and trailing spaces added by macOS drag-and-drop
GPX_PATH=$(echo "$GPX_PATH" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e "s/^'//" -e "s/'$//" -e 's/^"//' -e 's/"$//' -e 's/\\ / /g')
if [ ! -f "$GPX_PATH" ]; then
  echo "未找到文件: $GPX_PATH"
  read -r -p "按回车退出..."
  exit 1
fi
echo ""
python3 generate.py "$GPX_PATH"
echo ""
read -r -p "完成！按回车关闭窗口..."
