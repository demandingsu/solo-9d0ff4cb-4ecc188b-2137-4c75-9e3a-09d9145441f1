# 识字拼音课文 · Flask 逐字注音与打印

给小学语文/识字老师用的小工具：录入课文和词表，为每个词填写**多组逐字读音**；
系统自动判断每段连续汉字能否被词表完整覆盖、所有完整切词读法的逐字拼音是否一致，
一致即可生成 A4 直接打印的逐字拼音页；支持在指定字位人工固定用词/读音；
词或读音被删除后，原选择保留在原处并提示重选或取消；存在任何未解决问题时**暂停整篇打印**。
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
# 等价于：python3 -m compileall app run.py tests && python3 tests/selftest.py
```

自测使用 Flask 测试客户端 + 临时 SQLite，共 **121 项断言全部通过**，
完整日志见 `tests/selftest-result.txt`。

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

所有写操作同时支持浏览器原生表单（PRG + flash）和 JSON API（`application/json`），
便于自动化与自测；页面交互（动态读音框、点选、模态框）由 `app/static/app.js` 渐进增强，
JS 语法已用 `node --check` 校验。

## 目录结构

```
app/
  __init__.py   # create_app 工厂、配置
  db.py         # SQLite schema、连接、外键/busy_timeout
  engine.py     # 纯函数分析引擎（切段/切词图/共识/缺口/指定约束）
  services.py   # 行→引擎结构装配、示例课种子、前端引导数据
  routes.py     # 页面与表单/JSON 路由、校验、打印闸门
  templates/    # base/index/lesson/print (Jinja)
  static/       # app.css（工作台 + A4 打印样式）、app.js
tests/
  selftest.py       # 121 项端到端断言
  selftest-result.txt
scripts/verify.sh   # 编译 + 自测
run.py              # 本地启动入口
Dockerfile
docker-compose.yml
requirements.txt
```

## 已测到的结果（本环境实际执行）

- `bash scripts/verify.sh`：编译通过；**121/121 断言通过，退出码 0**（日志 `tests/selftest-result.txt`，
  最终一次在系统 Python 3.11、不设 `PYTHONPATH`、依赖取自项目内 `.pydeps/` 的干净环境下完成）。
  重点覆盖：
  - 同一课双字词 + 单字词产生 **16 种切词、16 组完整读法**，逐字拼音仍完全一致 → 打印页输出 8 个拼音字位；
  - `长` 两组读音 `cháng/zhǎng` → 精确标出字位分歧并暂停；指定 `zhǎng` 后恢复；
  - 跨切词分歧（`长` 单读 `cháng` vs `长大` 读 `zhǎng dà`）被正确识别，指定 `长大` 后一致；
  - `小猫吃鱼。` 缺「吃」→ 缺口片段精确定位为 `吃`（全局字位 3），补词后恢复 `xiǎo māo chī yú`；
  - 删除已选读音 → 选择行保留、`reading_id` 置空、快照在 → 页面提示重选 → 改选 `cháng` 恢复打印；
  - 删除已选词「学习」→ 选择行锚点/快照保留、外键置空 → 取消失效指定后靠自动切词恢复；
    以及重新添加同面词后在原处重选新 id 恢复；
  - 校验：音节数不符、非汉字词、重叠指定、词面与片段不一致、不存在的词、跨标点锚点均返回 400/表单错误；
  - 原生表单路径（建课、`readings_json` 隐藏域、批量文本域、表单选指定）与 flash 错误提示；
  - 首页、`/healthz`、404、示例课种子（JSON 与表单两种创建方式）。
- 用与 Docker 相同的命令 `gunicorn -w 2 -b 0.0.0.0:8000 'app:create_app()'` 真实启动并 curl 冒烟：
  首页/静态资源（css/js 200）/示例课 302 与工作台/打印页/
  JSON 建课→缺口阻断→补词恢复，全部符合预期；SQLite 文件跨 worker 持久化读写正常。
- 模板收尾时发现并修复了一个排版隐患：Jinja 循环标签周围的缩进换行会被
  `white-space: pre-wrap` 的课文/打印容器保留，可能导致字块间出现多余换行；
  已改为 Python 侧组装字位样式 + Jinja 空白控制的紧凑 token 流，渲染结果中字块之间
  无模板空白、原文换行仍保留为 `\n`。修复后用纯净系统 `python3 run.py` 启动并验证：
  `/healthz` 200、示例课打印页 200 且紧凑输出 8 个 `p-han` 与全部 8 个拼音音节。
- `docker-compose.yml` 通过 YAML 解析与关键字段核对；`Dockerfile` 关键指令核对通过；
  `node --check app/static/app.js` 通过。

## 余项与已知限制（如实说明）

- **本沙箱没有 Docker 二进制/守护进程，也无 root 安装权限**，因此未能在本机实际执行
  `docker compose build/up`；交付的 Dockerfile/compose 已做静态校验，且容器内启动命令
  （gunicorn 工厂）已在本机用同款 gunicorn + Flask 实测通过。在有 Docker 的环境执行
  `docker compose up --build` 即可验证镜像构建（需要能访问 PyPI 拉取 `Flask`/`gunicorn` 基础依赖）。
- 没有引入浏览器自动化做真实点击截图；前端逻辑经过 `node --check`、模板渲染与
  121 项含 HTML 内容断言的测试覆盖，建议首次在浏览器里走一遍点选/模态框交互。
- 拼音按老师原样录入（可带声调符号或数字调号），不做拼音规范化/多音字词典自动推断；
  一致性按字符串精确比较。
- 课文保存后若改动文字导致原锚点错位，选择不会自动平移，而是标记 `anchor_changed`，
  由老师在原处重选或取消（避免错误映射）。
- 定位为单机单老师工具：无登录/多用户权限；`SECRET_KEY` 与 SQLite 文件请按部署环境妥善管理。
- 切词/读法数量展示在 10 万处饱和（仅计数显示）；**共识判定本身是 DP 精确计算，不受截断影响**。
