# 识字拼音课文 · Flask 逐字注音、打印与跨篇预习推荐

给小学语文/识字老师用的小工具：录入课文和词表，为每个词填写**多组逐字读音**；
系统自动判断每段连续汉字能否被词表完整覆盖、所有完整切词读法的逐字拼音是否一致，
一致即可生成 A4 直接打印的逐字拼音页；支持在指定字位人工固定用词/读音；
词或读音被删除后，原选择保留在原处并提示重选或取消；存在任何未解决问题时**暂停整篇打印**。

在此之上新增**预习字音推荐工作台**（`/prep`）：老师选最多 6 篇自读课文、
填本班已经会读的字音、给每篇设一个陌生字音上限（合计最多 36 种陌生字音），
系统按各课文**校定读音**用精确优化求出「最少要提前教哪些 (字, 音)」：
篇内同字同音只算一次、教一次跨所有课文生效、同字异音分开算；
老师勾选实际教过的项后，按清单显示的字和音存入 SQLite 已会清单，再用各篇当前读音重算；
所选课文仍有校音问题时指出课名并暂停推荐，已记下的字音照留。
数据用 SQLite 保存，提供可一键启动的 Docker Compose。

## 快速开始

### 方式一：Docker Compose（推荐交付形态）

```bash
docker compose up --build
# 浏览器打开 http://localhost:8000
```

- 首次启动会构建镜像（`python:3.12-slim` + `requirements.txt`），gunicorn 双 worker 提供服务。
- SQLite 数据库保存在宿主机 `./data/app.db`（compose 挂载 `./data:/app/data`），容器重建不丢数据。
- 健康检查：`GET /healthz`。
- 如需改密钥：`SECRET_KEY=your-secret docker compose up -d`。

### 方式二：本地 Python 运行

```bash
python3 -m pip install -r requirements.txt
python3 run.py            # 监听 0.0.0.0:8000
# 或：gunicorn -w 2 -b 0.0.0.0:8000 'app:create_app()'
```

数据库默认在 `./data/app.db`，可用环境变量 `DATABASE_PATH` 改位置。

> 受限/离线环境若无法 `pip install`，可把依赖装到项目内 `.pydeps/`
> （`pip install --target=.pydeps -r requirements.txt`）；`run.py` 与 `tests/selftest.py`
> 会自动加载该目录，`scripts/verify.sh` 也会把它加入 `PYTHONPATH`。该目录已被
> `.gitignore` 与 `.dockerignore` 排除，不进入 Git 与镜像。

### 交付前自测

```bash
bash scripts/verify.sh
# 等价于：python3 -m compileall app run.py tests scripts/demo_prep.py && python3 tests/selftest.py
```

自测使用 Flask 测试客户端 + 临时 SQLite，共 **327 项断言全部通过**
（原有 T1–T9 共 121 项 + 新增 T10 预习推荐 206 项，其中含 120 组求解器与暴力枚举对拍），
完整日志见 `tests/selftest-result.txt`。

服务真实启动后的端到端演示记录见 `tests/prep-demo-result.txt`
（用 Dockerfile 同款命令 `gunicorn -w 2 -b 0.0.0.0:8000 'app:create_app()'`
起服务，再跑 `python3 scripts/demo_prep.py` 自动走完整闭环）。

## 使用流程

1. **建课文**：首页填写标题与课文原文（标点、空格、换行、字母数字都会把汉字分成不同的连续汉字段）。
   也可点「载入示例课」得到一节开箱即可打印的示例（`明天我们学习汉字。`，词表同时含双字词和单字词，
   存在 16 种切词，但逐字拼音完全一致，并带一条示范人工指定）。
2. **录词表**：在工作台「录入词表」输入纯汉字词语，按字数生成逐字读音框；
   一组框就是一组读法，可点「＋ 添加一组读音」填多组（如多音字 `长 → cháng / zhǎng`）。
   无脚本环境也可用「批量输入」：每行一组、组内空格分隔逐字音节。
   已有词可继续追加读音组、删除某组或删整个词。
3. **看分析**：课文每个汉字上方实时显示共识拼音；颜色含义：
   - 黑/灰拼音、浅底：所有完整读法在该字位一致；
   - 红框 + 多个候选拼音（如 `cháng / zhǎng`）：**读音分歧字位**；
   - 橙色虚线框 + `？`：**读法接不全的片段**（最大覆盖 DP 定位到具体缺口字串）；
   - 蓝框：该字位有人工指定；黄框：指定已失效（引用的词/读音被删或锚点错位）。
   下方「切词与读法概览」给出每段的切词方式数、完整读法组数和一条代表切分。
4. **人工指定**：点「✎ 指定某处用词/读音」进入点选模式，依次点片段首字、尾字（限同一段），
   在弹窗中选择词表中与片段同字的词，再选某组读音（或选「仅指定用词」）。
   分析只保留**符合全部指定**的读法；多条指定不能重叠（相邻可以）。
5. **删除后的保留与恢复**：
   - 删除被指定的**读音组**：选择行保留，`reading_id` 置空、读音快照仍在，卡片变黄并提示
     「请重新选择读音或取消」；点「重选」在原锚点弹窗中改选另一组读音即可恢复打印。
   - 删除被指定的**词**：其读音级联删除，选择的 `word_id/reading_id` 置空，但锚点区间、
     片段文字与词/读音快照全部保留；可「重选」（例如重新添加同面词后选新词）或「取消指定」
     （取消后回到自动求全部读法，若共识仍成立即恢复打印）。
6. **打印**：头部「打开打印页」。全部阻断项清零时，打印页输出 A4 逐字拼音版式
   （拼音在汉字上方，保留原文标点与换行），点「打印 / 另存为 PDF」即可；
   若仍有缺口、分歧或失效指定，打印页只显示问题报告和返回工作台入口，**不生成拼音页**。

## 预习字音推荐（跨篇最少预教，`/prep`）

入口：顶部导航「预习推荐」、首页「跨课文预习字音推荐」卡片，或课文工作台头部
「加入预习推荐」（把本课以默认上限 3 加入配置）。页面三张主卡片 + 右侧演示/规则栏。

### 操作流程

1. **选课文**：在「1. 选择自读课文 · 每篇设陌生上限」勾选最多 **6 篇**课文
   （前端在第 7 篇时阻止勾选并提示，服务端再次强校验）。每行显示汉字数与校定状态
   （「校定完成」或「N 个校音问题」），可点「打开课文」去处理问题；
   「全选校定完成的课 / 清空勾选」为无脚本也能用的原生表单之外的渐进增强。
2. **设上限**：每篇一个数字框 `cap_i`（0–36，默认 3），含义是**预教之后该篇仍允许
   剩下的陌生 (字,音) 种类数**。
3. **填本班已会字音**：在「2. 填写本班已经会读的字音」文本框按行填写，
   格式 `字 读音`，分隔符支持空格、逗号/顿号、分号、等号、冒号，也支持连写
   （`长zhǎng`）；例如 `长 zhǎng`、`天,tiān`、`了=le`。`#` 开头与空行跳过；
   两个汉字漏分隔（如 `坏行`）会报第 N 行格式错误，且**整批不入库**。
   点「只保存已会字音」可单独入库；点「生成最少预教清单」会先把文本并入已会清单再计算。
4. **看最少清单**：提交后配置（所选 id 与各篇上限）写入 `prep_state`，
   页面按各课**当前**校定读音重算并展示：
   - 顶部四个统计：篇数 / 合计陌生种类 / 最少预教数 / 已会数；
   - 每篇核对表：校定字音种类、当前陌生数、上限、本清单覆盖数、预教后剩余、是否达标；
   - 清单只列**最优解选中的条目**，每条显示 `字 + 音`、跨篇标签
     （如「跨 3 篇共用 · 教一次生效」）和出现该音的课文链接；复选框默认全选。
5. **勾选已教并闭环重算**：老师按实际教学情况取消/保留勾选，点
   「保存勾选的已教字音，并用各篇当前读音重算」。服务端把勾选项按**清单上显示的
   字和音原样** `UPSERT` 进 `known_pronunciations`（`source='recommend'`），
   然后立即用同一配置、各篇最新读音重新求解；已全部达标时显示「无需额外预教」。
   已会清单卡片列出全部条目（手填/勾选来源徽标），可逐条删除（删除后下次重算重新视为陌生）。
6. **校音问题闸门**：若所选任一课文 `analysis.printable` 为假（覆盖缺口、读音分歧、
   失效/重叠指定等），接口返回 `409 calibration_blocked` 与 `blocked_lessons`
   （课 id、课名、问题摘要）；表单路径保存配置后重定向回 `/prep#plan-result`，
   页面用红色面板**逐条指出课名**与「去处理」链接且不渲染清单。此时
   `known_pronunciations` 与 `prep_state` 都不受影响——**已经记下的字音照留**。
7. **容量边界**：选中范围合并去重后的陌生 (字,音) 合计超过 **36** 种时，
   返回 `capacity_exceeded`（带实际计数），页面提示先补已会或减课；恰好 36 种可正常精确求解。
8. **一键演示**：右侧（或首页 CTA）「载入预习演示方案」调用 `POST /prep/demo`，
   自动建 4 篇全部校定的单字词课文并写好 11 个示例已会项与上限
   （《秋天》《春天》《读书》《天地人》）。全新库下初始结果为 **8 种陌生、最少教 5 个**：
   `书 shū`（跨读书/天地人）、`了 le`（跨秋天/春天）、`人 rén`、`大 dà`、
   `天 tiān`（跨全部 3 篇）；全部勾选保存后重算为 0 项。命令行可复现：
   `python3 scripts/demo_prep.py http://127.0.0.1:8000`（记录见 `tests/prep-demo-result.txt`）。

### 计数与最优性规则（实现见 `app/prep.py`）

- **校定读音来源**：对每篇调用既有 `analyze()`；只有 `printable=True` 时才从
  `hi_info` 取每个字位的唯一 `pinyin`，按字位顺序去重得到该篇校定 `(字,音)` 类型集合
  （人工指定固定的读音同样计入）。
- **篇内去重**：同一篇里相同 `(字,拼音)` 无论出现多少次只算一个陌生种类；
  例如「长，长，长」两处 `zhǎng` 一处 `cháng`，校定类型只有 2 个。
- **跨篇共用**：全局条目是各篇陌生集合的并集；一个条目带「出现于哪些篇」的位集，
  选它一次就给所有所属篇各抵消 1 个待补名额。
- **同字异音分开**：键是 `(汉字, 拼音字符串)`；`长|cháng` 与 `长|zhǎng` 是两个独立条目、
  两行已会记录、两个求解变量。拼音按老师录入/校定的原样字符串精确比较，不做规范化。
- **精确最少解**：设第 `l` 篇陌生数 `u_l`、上限 `c_l`，则该篇至少要覆盖
  `need_l = max(0, u_l - c_l)` 个属于它的条目。求解器对条目做记忆化 DFS
  （状态为「各篇剩余待补名额」，带后缀可用量剪枝），求选中条目数的全局最小值；
  条目按 `(字,拼音)` 排序并在等优解中优先选最早键，因此返回**字典序最小的最优清单**，
  结果稳定可复现。n≤36、m≤6 时实测最长随机实例约 0.09s；自测中另有 120 组
  n≤9 随机实例与 `itertools` 暴力枚举对拍（最优大小 + 字典序完全一致）。
- 全教所有陌生条目必然满足任意非负上限，因此问题在本业务域内恒可行。

### HTTP / 数据接口（表单与 JSON 双支持）

| 方法与路径 | 作用 |
| --- | --- |
| `GET /prep` | 推荐工作台页面（按 `prep_state` 配置实时重算；问题/容量面板） |
| `GET /api/prep` | 全部课文摘要 + 已会清单 + 持久配置 + 当前 plan/blocked/capacity JSON |
| `POST /prep/plan` | 提交 `text_ids`（JSON 数组或表单多值）、`caps`（JSON 对象或 `cap_<id>` 表单字段）、可选 `known_text`；保存配置并返回/重定向到清单 |
| `POST /prep/known` | 保存手填已会字音：JSON `{known_text}` 或 `{items:[{hanzi,pinyin}]}`；表单 `known_text` |
| `POST /prep/taught` | 保存勾选的已教项：JSON `{items:[{ch,pinyin}|{hanzi,pinyin}|[字,音]}`；表单复选框 `taught=字\|音`（JS 另送 `taught_json`）；保存后重算 |
| `POST /prep/known/<id>/delete` | 删除一条已会字音 |
| `POST /prep/demo` | 载入 4 篇演示方案并返回初始 plan |

错误约定：`400 no_selection / too_many_lessons / bad_cap / bad_selection / capacity_exceeded`、
`404 lesson_missing / not_found`、`409 calibration_blocked`（payload 含 `blocked_lessons`）。
表单请求的错误走 flash + 302 回 `/prep#plan-result`，JSON 请求返回结构化错误体。

## 判定规则（核心实现见 `app/engine.py`）

- **连续汉字段**：对原文做 CJK 汉字正则匹配，两个汉字匹配项在原文中首尾相接才属同一段。
- **切词图**：位置 `i→j` 的边表示用某个词覆盖 `s[i:j]`，每条词边携带该词的一组逐字读音；
  读音组音节数必须等于词字数（录入时强校验），没有可用读音的词不产生边。
- **全读法一致性（精确，不靠枚举爆炸）**：在图上做正/反向可达 DP。
  一条「词×读音」边属于某条完整读法，当且仅当起点可达边首且边尾可达段尾。
  对每个字位收集所有这类边给出的音节集合：单元素即共识拼音；多元素即分歧字位。
  该集合与「枚举所有切词×读音组合后逐字比较」完全等价。
- **覆盖缺口定位**：另跑允许跳过单字的最大覆盖 DP（最大化被词覆盖的字数），
  回溯出连续未覆盖字串作为「对应片段」。
- **人工指定约束**：有效指定把对应区间切成强制边（固定词，可选固定读音），
  其余自由区间独立做上述 DP 后拼接；失效指定不参与约束，直接成为阻断项。
- **打印闸门**：`analysis.printable` 为真当且仅当没有失效/错位指定、没有覆盖缺口、没有分歧字位。

## 数据模型（SQLite）

- `texts(id, title, content, created_at, updated_at)`：课文。
- `words(id, text_id→texts ON DELETE CASCADE, word, UNIQUE(text_id,word))`：词表。
- `readings(id, word_id→words ON DELETE CASCADE, pinyin_json)`：每组逐字读音 JSON 数组。
- `manual_selections(id, text_id, han_start, han_end, span_text,
  word_id→words ON DELETE SET NULL, reading_id→readings ON DELETE SET NULL,
  word_snapshot, reading_snapshot, 时间戳)`：人工指定与删除后保留的快照。
- `known_pronunciations(id, hanzi, pinyin, source('manual'|'recommend'),
  created_at, updated_at, UNIQUE(hanzi,pinyin))`：班级「已会字音」清单。
  老师手填与勾选推荐项都按清单显示的字和音原样 `UPSERT`；同字异音是不同行，
  重复勾选只刷新 `updated_at`。该表是班级级、跨课文共享的。
- `prep_state(id CHECK=1, text_ids_json, caps_json, updated_at)`：预习工作台最近一次
  选择的课文 id 与每篇上限（单行），支撑「勾选保存 → PRG 回 `/prep` → 按当前读音重算」
  的闭环在刷新/跳转后仍用同一批配置。

所有写操作同时支持浏览器原生表单（PRG + flash）和 JSON API（`application/json`），
便于自动化与自测；页面交互（动态读音框、点选、模态框、预习页 6 篇上限拦截与勾选采集）
由 `app/static/app.js` 渐进增强，JS 语法已用 `node --check` 校验。

## 目录结构

```
app/
  __init__.py   # create_app 工厂、配置
  db.py         # SQLite schema（含 known_pronunciations / prep_state）、连接、外键/busy_timeout
  engine.py     # 纯函数分析引擎（切段/切词图/共识/缺口/指定约束）
  prep.py       # 预习推荐纯逻辑：已会文本解析、校定读音提取、精确最少预教求解、视图装配
  services.py   # 行→引擎结构装配、示例课种子、预习演示方案种子、前端引导数据
  routes.py     # 页面与表单/JSON 路由、校验、打印闸门、/prep 系列路由
  templates/    # base/index/lesson/print/prep (Jinja)
  static/       # app.css（工作台 + A4 打印 + 预习推荐样式）、app.js
tests/
  selftest.py            # 327 项端到端断言（T1–T9 打印闭环 + T10 预习推荐）
  selftest-result.txt    # 最近一次 verify.sh 完整日志（327/327）
  prep-demo-result.txt   # 对真实 gunicorn 运行 scripts/demo_prep.py 的演示记录
scripts/
  verify.sh        # 编译 + 全量自测
  demo_prep.py     # 对运行中的服务自动演示预习推荐完整闭环（仅标准库）
run.py              # 本地启动入口
Dockerfile
docker-compose.yml
requirements.txt
```

## 已测到的结果（本环境实际执行）

- `bash scripts/verify.sh`：编译通过（含 `scripts/demo_prep.py`）；**327/327 断言通过，退出码 0**
  （日志 `tests/selftest-result.txt`；本环境系统 Python 3.11 无 pip/Flask，依赖装在项目内
  `.pydeps/`，由 verify.sh 自动加入 `PYTHONPATH`）。原有 T1–T9 的 121 项全部保持通过。
- 新增 T10（206 项）重点覆盖任务要求的两条主线与全部边界：
  - **跨篇共用**：A《明天》{明,天}、B《天上》{天,上}、C《上山》{上,山}，
    上限 `1/0/1` 时，三篇并集合去重后只有 4 种陌生（三篇计数和为 6），
    精确最少解为 `{上 shàng, 天 tiān}` 共 2 项——`天` 覆盖 A/B、`上` 覆盖 B/C，
    教一遍即让三篇预教后剩余 `1/0/1` 全部达标；
  - **同字异音分开 + 篇内去重**：《长，长，长》用三条相邻指定把三处校定为
    `zhǎng/cháng/zhǎng`，上限 0 时推荐恰为 `长|cháng`、`长|zhǎng` 两个独立条目
    （`zhǎng` 重复出现只算一次，`pair_count=2`）；
  - **勾选入库与重算闭环**：勾选项以清单显示的 `(字,音)` 写入 SQLite
    `known_pronunciations`（`source='recommend'`）；保存后同配置重算为 0 项；
    手填 `明 míng / 山 shān` 入库后重算，并集合从 6 计数口径降到 2；
  - **改音后重算**：把 B 课「上」的读音组由 `shàng` 删除并新增 `shǎng`
    （C 课是独立词表，其 `上 shàng` 不变），`GET /api/prep` 立即重算出新清单
    `[上|shǎng]`；旧的 `上 shàng` 已会行原样保留，勾选 `shǎng` 后清单变 0，
    已会清单中 `上/shàng` 与 `上/shǎng` 分两行共存；
  - **校音问题闸门**：《小猫吃鱼。》缺「吃」时，JSON 返回 409 `calibration_blocked`
    且 `blocked_lessons` 带课名《待校课 小猫吃鱼》；表单 POST 302 后 `GET /prep`
    持久渲染红色暂停面板与「去处理」链接、不输出勾选清单；暂停前后
    `known_pronunciations` 行数不变；
  - **边界与校验**：选 7 篇 → `too_many_lessons`；空选择 → `no_selection`；
    上限 `abc/-1/40/36.5` → `bad_cap`；不存在课文 → 404 `lesson_missing`；
    37 种陌生 → `capacity_exceeded`（带计数 37），恰好 36 种 → 精确求解返回 36 项；
  - **求解器对拍**：120 组 n≤9 随机实例的最优大小与字典序最小解和
    `itertools.combinations` 暴力枚举完全一致；36 项规模的最坏随机实例耗时约 0.09s；
  - **演示方案**：独立临时库 `POST /prep/demo` 返回 4 篇与初始 5 项清单
    `[书|shū, 了|le, 人|rén, 大|dà, 天|tiān]`（`天` 跨 3 篇）；
    无 JS 表单只勾选 `书/了` 提交 → 302 → 重算为 `[人,大,天]` 3 项，
    两行以 `source=recommend` 入库；首页 CTA、导航、课文页「加入预习推荐」表单均渲染。
- 用与 Docker 完全相同的启动命令
  `PYTHONPATH=.pydeps DATABASE_PATH=/tmp/prep-live/app.db python3 -m gunicorn -w 2 -b 0.0.0.0:8000 --timeout 60 'app:create_app()'`
  真实起双 worker 服务，并运行 `python3 scripts/demo_prep.py` 完成
  「健康检查 → 载入演示 → 5 项最少清单（含每篇核对）→ 全选保存入库 → 重算 0 项 →
  分歧课触发 409 点名暂停 → 已会 16 条照留」全流程，驱动退出码 0，
  完整记录存于 `tests/prep-demo-result.txt`；期间 `GET / /prep /healthz` 与
  `/static/app.css /static/app.js` 均 200，SQLite 中新表与 5 条 recommend 记录、
  `prep_state` 配置均跨 worker 持久化可读。
- `docker-compose.yml` 通过 PyYAML 解析与关键字段核对（服务名/镜像、`8000:8000`、
  `./data:/app/data` 卷、`DATABASE_PATH=/app/data/app.db`、healthcheck）；
  `Dockerfile` 关键指令核对通过（仅 `COPY app ./app` + `run.py`，新增 `app/prep.py`
  与 `templates/prep.html` 随 `app/` 自动入镜像，无新依赖）；
  `node --check app/static/app.js` 通过；`python3 -m compileall` 全部通过。
- （既有能力的实测保留）同一课双字词 + 单字词产生 **16 种切词、16 组完整读法**，
  逐字拼音仍完全一致 → 打印页输出 8 个拼音字位；`长` 两组读音分歧标出并暂停、
  指定后恢复；缺口精确定位、删除读音/词后的快照保留与重选恢复、各类 400 校验、
  原生表单 PRG、示例课种子等 T1–T9 断言在新增功能后仍全部通过。
- 模板收尾时曾修复排版隐患：Jinja 循环标签周围缩进换行会被 `white-space: pre-wrap`
  容器保留；已改为 Python 侧组装字位样式 + Jinja 空白控制的紧凑 token 流。

## 余项与已知限制（如实说明）

- **本沙箱没有 Docker 二进制/守护进程（也无 podman、`/var/run/docker.sock` 与 root/sudo）**，
  因此仍未能在本机实际执行 `docker compose build/up`；交付的 Dockerfile/compose 已做
  YAML 解析与关键字段静态核对，且容器内启动命令（`gunicorn -w 2 ... 'app:create_app()'`）
  已在本机用同款 gunicorn 27 + Flask 3.1 双 worker 真实启动，跑通了含新功能的完整
  HTTP 闭环与 `scripts/demo_prep.py` 演示（记录 `tests/prep-demo-result.txt`）。
  在有 Docker 的环境执行 `docker compose up --build` 即可验证镜像构建
  （需要能访问 PyPI 拉取 `Flask`/`gunicorn` 基础依赖；新功能只用标准库与既有 Flask）。
- 没有引入浏览器自动化做真实点击截图；预习页的 6 篇上限拦截、全选/全不选、
  `taught_json` 采集等前端增强经过 `node --check`，且无 JS 时原生表单
  （复选框 `taught=字|音`、多值 `text_ids`、`cap_<id>`）同样可完成全流程，
  表单路径已有端到端断言；建议首次在浏览器里走一遍演示按钮与勾选交互。
- 拼音按老师原样录入（可带声调符号或数字调号），不做拼音规范化/多音字词典自动推断；
  已会匹配与推荐计数都按 `(汉字, 拼音字符串)` 精确比较——`zhǎng` 与 `zhang3`
  会被视为不同音，这与既有打印一致性规则一致。
- 预习推荐的容量口径是「选中课文并集的陌生 (字,音) ≤ 36 种、课文 ≤ 6 篇」，
  超出会明确报错/提示而不是截断求解；上限 `cap_i` 允许 0–36 的整数。
  求解器在该规模下为精确 DP（已对拍暴力枚举），没有引入近似贪心。
- 预习配置 `prep_state` 是单机单老师的单行配置；已会清单是班级级全局表，
  不区分多个班级/老师（与本工具「单机单老师」定位一致）。
- 课文保存后若改动文字导致原锚点错位，选择不会自动平移，而是标记 `anchor_changed`，
  由老师在原处重选或取消（避免错误映射）；这类问题会同时成为预习推荐的校音闸门阻断项。
- 定位为单机单老师工具：无登录/多用户权限；`SECRET_KEY` 与 SQLite 文件请按部署环境妥善管理。
- 切词/读法数量展示在 10 万处饱和（仅计数显示）；**共识判定与预习求解本身都是精确计算，不受截断影响**。
