# 维护指南

## 从哪里改

| 需求 | 主要文件 | 验证入口 |
| --- | --- | --- |
| 综合工作台、设备列表、城市资源目录 | [dist/workbench.js](dist/workbench.js)、[dist/api.js](dist/api.js)、[dist/overview.css](dist/overview.css) | `#overview`、`#devices`、`#video` |
| 路由、事件表格、通用弹窗 | [dist/app.js](dist/app.js)、[dist/api.js](dist/api.js) | `#events`、`#search` |
| 设备类型和采集板块 | [backend/device_types.py](backend/device_types.py)、[backend/main.py](backend/main.py) | `GET /api/bootstrap` 中的 `device_sections` |
| 城市和区县 | [backend/store.py](backend/store.py) 中的 `DISTRICTS_BY_CITY`，静态演示用 [dist/app.js](dist/app.js) | 新增设备、人工上报、视频资源目录 |
| 视频预览、录像和手机推流接收 | [backend/video.py](backend/video.py)、[backend/recordings.py](backend/recordings.py)、[backend/media_receiver.py](backend/media_receiver.py) | 设备管理、实时监控和历史回放 |
| 手机实时定位 | [backend/mobile_location.py](backend/mobile_location.py)、[dist/maps.js](dist/maps.js) | 设备详情中的手机定位、市级地图 |
| 地图提供商、Key、坐标转换和边界 | [backend/maps.py](backend/maps.py)、[dist/maps.js](dist/maps.js) | 系统设置中的地图配置、`#map` |
| 本地与云端识别、模型类别映射 | [backend/detection.py](backend/detection.py)、[backend/cloud.py](backend/cloud.py)、[dist/api.js](dist/api.js) | 系统设置、视频识别任务、事件审核 |
| 事件状态、重复发现与对外上报 | [backend/services.py](backend/services.py)、[backend/main.py](backend/main.py) | 人工上报、事件审核处置、事件上报管理 |
| 清理历史、储存文件与保留策略 | [backend/history.py](backend/history.py)、[backend/storage.py](backend/storage.py)、[backend/storage_items.py](backend/storage_items.py) | 历史数据检索、系统设置中的存储管理 |
| 认证、权限和加密 | [backend/security.py](backend/security.py)、[backend/main.py](backend/main.py) | `/api/session`、账号管理、非管理员访问测试 |
| Linux 部署、Windows 启停 | [deploy/](deploy/)、[scripts/](scripts/)、[Linux 部署](DEPLOY-LINUX.md) | 服务健康检查与实际浏览器 |

正式入口由 FastAPI 服务 HTML，设置 `window.URBAN_LOCAL` 后加载实际 API。正式前端从 `/api/bootstrap?compact=true` 读取配置、设备和用户权限。事件列表用 `/api/events` 按页面筛选与分页，统计用 `/api/events/summary` 汇总全部可见事件，CSV 用 `/api/events/export.csv` 按筛选条件流式生成。工作台定时获取摘要、近期事件及待办队列。地图展示近期有定位信息的事件，完整历史在事件检索中查询。事件排序、聚合和各队列条件在 [backend/event_queries.py](backend/event_queries.py) 维护。`dist/` 是直接维护和发布的前端目录。调整已有 JS 或 CSS 后，更新 [dist/index.html](dist/index.html) 对应的版本参数，刷新实际业务页面验证。静态演示可用于测试页面外观，带数据的操作以 FastAPI 入口验收。

## 新增采集板块

1. 在 `backend/device_types.py` 的 `SECTIONS` 中添加一个条目，填写稳定的 `id`、中文 `label` 和该板块对应的设备类型列表 `types`。每个设备类型分配到一个板块。
2. 如需迁移旧名称，在该文件的 `normalize()` 添加兼容规则。现有示例将旧的「手机巡查」读入为「电动车巡查」。继续使用原设备编号，录像和事件通过编号关联。
3. 重启本机隔离服务。用管理员新增和编辑设备，再用查看人员验证工作台计数、实时监控切换、区县目录和设备列表。面板来自 `device_sections`，新增条目会在这些页面显示。

## 配置地图及定位

- `tile` 使用自定义 XYZ 瓦片。留空时使用本地坐标网格。高德需要 Web Key 和安全密钥，百度需要浏览器端 AK。可单独保存服务端 Key，当前地图浏览不需要调用服务端地理编码。
- 同一坐标位置在不同底图坐标系中会偏移。业务坐标系用于解释已有设备、事件和中心经纬度，GeoJSON 坐标系用于解释上传文件。更换设置前先确认原始设备经纬度的来源。WGS 84 的三个选项用于工程界面配置，当前按同类 GPS 经纬度投影。
- 浏览器只从 `GET /api/map/browser` 得到当前提供商的浏览器 Key 与边界。高德安全密钥由后端在 `/_AMapService/` 代理请求时使用。服务端 Key 与其他业务凭据保存在数据库的加密字段中。
- MediaMTX 自动接入的巡查设备可从 App 上报定位。排查时先核对活动发布会话、推流名称和网站地址，再看设备的最后定位时间和坐标来源。对接旧版 App 时使用设备详情的接入码。

## 清理行为与版本兼容

手动清理先预览记录数，再提交服务端签发的预览令牌。前端可从事件行、识别任务行、运行报告、历史数据检索或存储管理发起对应范围的操作。修改清理规则时验证管理员权限、取消、预览过期、重复提交和关联记录。

`removed_items` 保存需要从界面隐藏但仍被使用的记录标记。运行中的任务和仍被引用的资源可能使用此方式保留，界面清理量与实际释放磁盘空间可能不同。操作日志清理完成后会写入一条新的清理记录。自动策略针对录像与备份，首次启用前核对保留天数和磁盘空间。

## 开发与检查

Windows 使用项目虚拟环境，Linux 可将命令中的 Python 替换为 `.venv/bin/python`。

```powershell
npm run check
.venv/Scripts/python.exe -m pip check
.venv/Scripts/python.exe -m pytest tests -q
```

`tests/test_api.py` 使用临时数据库。浏览器联调时也设置独立数据目录与端口。下面的示例会建立一个新目录，首次访问需要创建测试管理员。

```powershell
$env:URBAN_DATA_DIR = Join-Path ([IO.Path]::GetTempPath()) ('urban-dev-' + [guid]::NewGuid())
.venv/Scripts/python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 4179
```

- 修改 UI 后验证管理员和查看人员各自可用的页面，并检查浏览器控制台。
- 修改视频时使用实际 FFmpeg 与浏览器验证播放、抓拍和启停。预览转码由硬件资源决定容量，识别任务仍有独立并发控制。
- 修改地图或云识别时先使用模拟请求验证字段和权限，再用获授权的真实 Key 及现场数据验收。
- 修改数据库时同时检查空库和旧库数据。部署更新前备份数据库、加密密钥和相关媒体，保留上一版程序以便回滚。

## 从源码打包

```powershell
.venv/Scripts/python.exe scripts/package-release.py --target linux --output-dir releases
.venv/Scripts/python.exe scripts/package-release.py --target windows --mediamtx-dir runtime/mediamtx --output-dir releases
```

安装包使用独立文件清单和 SHA-256。需要 MediaMTX 一体包时，加上 `--mediamtx-dir runtime/mediamtx`，准备相应平台的二进制和许可证。Windows 包需 `windows_amd64/`，Linux 一体包需 `linux_amd64/` 与 `linux_arm64/`。源代码提交包含 MediaMTX 接入逻辑和部署模板。运行二进制通过发行包分发。

日后从 GitHub 克隆本项目，在新分支修改、验证并提交。发布前检查 `git diff --cached --name-status`。运行数据库、加密密钥、用户媒体、日志、截图、测试数据和测试账号材料应保存在版本控制外。程序更新与数据库恢复按 [Linux 部署说明](DEPLOY-LINUX.md) 操作。

