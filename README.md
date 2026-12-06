# 社区凸版印房

印房用这个本机服务处理双面活动卡。版师发行双面校样，印务按固定发行版给原纸制单，印工在压台翻面和转向，复核员根据实际落点领补压单，领件员凭交件号查原据。

## 运行

使用 Python 3.11 标准库。从项目根目录运行控制台提供的完整回归入口和业务样例。

```sh
python3 -B check_project.py
python3 -B -m samples.demo
```

在两个终端分别启动服务。数据库路径的父目录应已存在。两端仅监听 IPv4 环回地址。压台的内部接口供本机印务端使用。

```sh
python3 -B -m press.http --db press.sqlite --port 8121
python3 -B -m orders.http --db workshop.sqlite --port 8120 --press-url http://127.0.0.1:8121
```

启动只创建缺失的结构。重用同一对数据库可恢复发行、印单、装纸、实录、待核请求和已封存交件。样例自行启动两个环回服务，通过业务请求导入 `samples/day.json`，使用样例自己的临时库。

## 印务 HTTP 接口

POST 接收 JSON 对象，GET 的查询参数各出现一次。业务编号是非空字符串。纸面为 `front` 或 `back`，方向为整数 `0`、`90`、`180` 或 `270`。下表使用样例编号。

| 入口 | 请求 | 结果 |
|---|---|---|
| POST `/proof` | `edition_id`、`source`、`faces`。每面有 `width`、`height`、`cells` | 固定发行版和来源 |
| GET `/proof?edition_id=E1` | 发行号 | 已发行校样 |
| POST `/sheet` | `order_id`、`paper_id`、`edition_id` | 固定逐纸印单 |
| GET `/sheet?order_id=O1` | 印单号 | 原印单及两面要求 |
| POST `/load` | `paper_id`、`face`、`turn` | 新的 `loading_id` 和实际姿态 |
| GET `/load` | 无 | `loading` 为当前装纸或 `null` |
| POST `/impress` | 普通压印给 `request_id`、`order_id`、`face`。补压给 `request_id`、`touchup_id` | 实压结果、明确拒绝或待核 |
| GET `/inspect?order_id=O1` | 印单号 | 本次复核的目标、覆盖、欠压和已提交实录 |
| POST `/touchup` | `touchup_id`、`order_id`、`face`、`cell` | 对当前欠压签发的固定义务，或原号复领 |
| GET `/status?touchup_id=T1` | 补压单号 | `unstarted`、`pending` 或带原首执的 `settled` |
| POST `/deliver` | `delivery_id`、`order_id` | 固定验合及逐面印证 |
| GET `/deliver?delivery_id=D1` | 交件号 | 原封存内容 |

普通执行成功带 `receipt`，每份实录包含原印单、纸号、实际朝上面、实际装纸任次、方向、纸面尺寸、台面格和实压号。补压成功另外带 `touchup_id` 及首执的 `paper_cell`。补压换装或重投时仍只有首次真实落压。执行原请求号同参可续办和复领，异参冲突。另一个请求号续办同一补压单同样复领该单首压。发行、印单、补压单及交件按自己的编号维持同参复领。崭新的装纸请求每次登记一个任次。

HTTP 400 表示输入无效，404 表示对象或路径未知，409 表示编号冲突、无此欠压、纸未验合或明确未落压的拒绝。普通执行及补压的明确拒绝体包含 `state: rejected` 和 `reason`，原因可为 `no_paper`、`wrong_paper` 或 `wrong_face`。执行失答返回 HTTP 202 与 `state: pending`。查单正常返回 HTTP 200，待核时没有 `receipt`。单次查不到印证且仍有未确认尝试时继续待核。复核或新交件无法读取实压证据时返回 503。已封存交件可直接按号读取。

## 格和印证

各面从该面印刷侧看，左上为 `(0,0)`，向右、向下递增。背面沿同样口径独立观察。宽 `W`、高 `H` 的合法目标满足 `0 ≤ x < W` 且 `0 ≤ y < H`。顺时针方向 `0`、`90`、`180`、`270` 对应台面格 `(x,y)`、`(H-1-y,x)`、`(W-1-x,H-1-y)`、`(y,W-1-x)`。90 和 270 度交换台面宽高。输入重复目标会去重，明确的空目标以空集计算。版外格或缺面拒绝整份发行。

每面覆盖取同一原印单与原纸实录反算后的并集。欠压用冻结目标减去该面覆盖。二维格数组按行、列排列，同格出处按实压号排列。封存使用同一次复核的版源、两面覆盖、欠压和实录。旧交件查询返回该快照。

样例以四列三行 E1 制发 O1，正面转 90 度压两个格，复核发现背面左上欠压。背面 0 度领 T1 后在扣住投递时转 180 度。首次落压后扣回包，重开并换姿态后仍取得原实压。复核归回背面左上，交件按原号可查。
