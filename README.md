# 率土之滨 · 同盟军功系统

登录游戏后自动抓取游戏数据（战报/同盟成员/主公簿），上传到中心服务器，
按可配置规则统计每位成员的军功，支持排行榜、战报明细、攻城考勤与导出。

架构：**盟友电脑装抓包 exe（StzbCapture.exe）+ 中心服务器（server）+ Web 面板**。

---

## 一、工作原理

率土之滨客户端与游戏服之间是 **TCP 明文** 通信（游戏推送源端口 `8001`）。
采集端用 Npcap 被动监听这些数据（纯只读，不注入、不修改任何游戏数据），
解析出三类关键协议：

| 协议号 | 数据 | 用途 |
|---|---|---|
| `10` | 同盟战报（当前版本实测） | 武勋/杀敌/主力/拆迁/攻城考勤 的全部计算原料 |
| `92` | 同盟战报（旧版协议号，兼容保留） | 同上 |
| `6231` | 单场战报详情回放 | 武将统计/战法统计（普通杀伤/战法杀伤/释放/救援/损失/伤兵） |
| `103` | 同盟成员列表 | 玩家 id、分组、势力、总武勋、贡献 |
| `3686` | 主公簿 | 角色名、服务器、同盟、历史数据 |

协议帧格式（2026-10 于 X6070 区实测校准）：

```
[0:4]   int32 大端  帧长 N（总帧长 = N + 4）
[4:8]   int32 大端  协议号 cmdId
[12]    byte        数据类型（3 = zlib 压缩 JSON；5 = XOR 0x98 混淆字符串；2 = 裸 JSON）
[17:]   负载（type=3）；type=5 负载从偏移 13 开始
```

实测口径备注：
- 游戏数据通道为 **TCP 8001 明文**（443 是登录/HTTP 通道，均为 TLS，不可用）
- 当前版本战报的 `attacker/defender_gongxun` 恒为 0，战报级战果用 `xwc`（杀敌）；
  官方武勋以成员表 `wu` 字段为准
- 军功榜只统计本盟成员（同盟名取自主公簿），`wid_name='战场'` 的遭遇战不计攻城/考勤

战报详情字段（cmd 6231 回放串，已与游戏界面逐位校准）：
- `6tN = [普通杀伤, 战法杀伤, 战法释放次数, 救援]`
- `4bN = [[普攻次数, 普攻杀伤], [战法ID, 释放次数, [_,杀伤], [_,救援]], ...]`
- `68N = [剩余兵力, 总伤兵]`；`6pN = 本场伤兵`；**损失 = 初始兵力 − 剩余兵力**
- cmd 10 战报对象另含：武将ID/等级/兵力/红度（advance 首位）/政策/战法(ID+等级)/宝物(ID+强化+词条)/兵种/阵容
- ID→名称映射存于服务器 `settings`（`hero_names` 395 条 / `skill_names` 614 条 /
  `gear_names` 90 条 / `army_names` 42 条），来源 stzbBattleSimulator 数据表 + 实测校验 23/23，
  生成脚本 `research/names/build_names.py`；新战法可加 `MANUAL_SKILLS` 手工补录

## 二、目录结构

```
率土之滨军功/
├── protocol.py              协议解析共享库（帧/解压/混淆/字段映射）
├── capture/
│   ├── agent.py             采集端源码（打包为 StzbCapture.exe）
│   └── agent_config.json    采集端配置（服务器地址/令牌/网卡）
├── server/
│   ├── app.py               服务器：Flask API + Web 面板
│   ├── db.py                SQLite 数据层
│   ├── rules.py             军功规则引擎（可配置权重）
│   ├── templates/ static/   Web 面板
│   └── server_config.json   服务器配置（端口/令牌/数据库）
├── simulator/
│   └── game_simulator.py    游戏流量模拟器（开发/测试用）
├── tests/                   单元测试 + API 冒烟测试
├── dist/StzbCapture.exe     采集端成品（构建后生成）
└── research/                协议逆向参考资料
```

## 三、服务器部署（一台有公网/内网 IP 的机器）

```bash
pip install flask
python server/app.py --host 0.0.0.0 --port 8787 --token 换成你自己的令牌
```

浏览器打开 `http://服务器IP:8787` 即为管理面板（总览/军功排行/战报明细/攻城考勤/同盟成员/军功规则）。

配置也可以写在 `server/server_config.json`：

```json
{ "host": "0.0.0.0", "port": 8787, "token": "你的令牌", "db": "server/data/jungong.db" }
```

> 生产环境建议：前面套一层 Caddy/Nginx 加 HTTPS，或至少把令牌改成复杂随机值。

## 四、盟友电脑（采集端）部署

1. 安装 **Npcap**（https://npcap.com ，安装时勾选 "WinPcap API-compatible Mode"）
2. 解压采集端文件夹，编辑 `agent_config.json`：

```json
{
  "server_url": "http://服务器IP:8787",
  "token": "和服务器一致的令牌",
  "iface": "",
  "bpf_filter": "tcp and src port 8001"
}
```

3. **右键管理员运行** `StzbCapture.exe`（Npcap 抓包需要管理员权限）
4. 打开 MuMu 模拟器并登录游戏，进游戏后点开一次 **同盟成员面板** 和 **战报**，
   数据即开始自动上报（主公簿数据在点开自己主公簿时上报）

常用命令：

```bash
StzbCapture.exe --list-ifaces                 # 查看网卡（选 MuMu 走的网卡）
StzbCapture.exe --iface "\Device\NPF_Loopback" # 手动指定网卡
StzbCapture.exe --replay a.pcap                # 离线重放补数据
```

断网时数据会缓存到 `spool.jsonl`，恢复后自动补传，不丢数据。

### MuMu 模拟器说明

MuMu 与采集端在同一台 PC 时，模拟器流量走 Windows 网络栈，Npcap 可直接抓到。
默认自动选网卡（优先环回）；如抓不到，用 `--list-ifaces` 找到 MuMu 对应网卡后
在 `agent_config.json` 的 `iface` 里指定即可。

## 五、军功规则（可配置）

**军功 = Σ(指标 × 权重)**，在面板「军功规则」页随时调整，即时生效：

| 指标 | 口径 | 默认权重 |
|---|---|---|
| 武勋 | 战报下发的单场武勋累计（进攻方 + 防守方） | 0 |
| 杀敌 | 战报下发的 xwc 累计 | 0 |
| 出战 | 作为进攻/防守方的战报次数 | 10 |
| 攻城 | 进攻方、city_type>0、主力（garrison=0） | 50 |
| 拆迁 | 进攻方、拆迁队（garrison=1） | 30 |
| 考勤 | 按 (目标坐标, 时间窗) 去重的攻城事件参与数 | 100 |

口径开关：
- **忽略 NPC 战斗**：npc=1 的战报不计任何指标（默认开）
- **防守方计入**：防守获得的武勋/杀敌/出战是否计分（默认开）
- **考勤时间窗**：同一坐标 N 小时内的攻城算同一事件（默认 4）

想直接按官方武勋计军功：把「武勋」权重设为 1、其余设 0。

## 六、开发与测试

```bash
# 协议库单元测试（18 项）
python -m unittest discover tests -v

# 服务器 API 冒烟测试（5 项，需先启动服务器）
python tests/test_server_api.py

# 端到端验证：模拟游戏流量 → 真实 Npcap 抓包 → 服务器
python simulator/game_simulator.py --loop                      # 终端1：游戏模拟器
python server/app.py --db server/data/e2e.db                   # 终端2：服务器
python capture/agent.py --duration 30                          # 终端3：采集端
python -c "import socket; s=socket.create_connection(('127.0.0.1',8001)); print(len(s.recv(65536)))"  # 触发推送

# 打包采集端 exe
build_exe.bat
```

## 七、合规说明

本工具仅被动监听自己电脑上的游戏网络数据，用于同盟内部的出勤/军功统计，
不修改游戏数据、不模拟操作、不提供任何游戏内自动化。请仅在自己的账号/设备上使用，
遵守游戏用户协议与当地法律法规。
