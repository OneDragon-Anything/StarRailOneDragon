"""给一帖攻略生成细读文件:开头的材料由脚本照攻略的原始记录填好,正文和结尾两章留空骨架。

头部写什么、正文怎么分章,规矩见本 skill 的 `references/写阵容攻略的流程.md` 第 3 节。

开头的材料有五块:头部、作者写的说明、三份上场名单、终局装备(分优选和次选,带类别)、主角光环(每个角色分优选和次选)。
一律照原始记录里最后编辑时间最新的那一条抄,作者后来改过阵容的帖也是最新版本。

材料两处:
  - 逐帖摘要:.debug/game_data/currency_war/plaza/reading_notes_v47/R<n>-digest.txt,一帖一段。
    标题行最后括号里的 8 位是攻略 id,也是原始记录 id 的开头。原始记录里找不到这一帖的时候才退回照它抄。
  - 攻略的原始记录:同目录的 lineups_Hot.jsonl、lineups_HotHard.jsonl,一帖一条。
    作者、发布日期、榜单名、每个角色在阵容里排在哪一栏,只有这里有。
    前一个文件是不带筛选拉的(页面「推荐」「最新」两个榜),后一个是打开页面「适用超频博弈」开关拉的;
    文件名里的 Hard 是历史叫法,和难度没有关系。重新拉取以后用 plaza_merge.py 并进这两个文件。
    同一帖常常两份榜单里各有一条;作者后来改过阵容的,记录里会有两个版本。

用法(项目根):
  # 生成细读文件,并写明它属于哪篇阵容攻略的哪一种打法(同时往 _清单.md 写一行)
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_read_files.py 6af6bbe1 6af8acca --guide 景元连击召唤 --style 4连击4召唤 --why 为什么算进这一篇
  # 先试写,不进追踪目录
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_read_files.py 6af6bbe1 --out .debug/temp/某个文件夹
  # 把全部逐帖摘要和原始记录对一遍名单,报告写进文件
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_read_files.py --check-all --report .debug/temp/某个文件.txt
  # 按清单给一篇阵容攻略算统计(读的顺序、角色在各档里的出现率、每个阶段谁出场最多、终局羁绊、投资、终局装备和主角光环),细读开工以前先算一份
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_read_files.py --stats --guide 景元饮月双龙吟
  # 细读完以后,只按进度文件里记了「已细读」的帖再算一份统计,另存成 _统计-<攻略名>-细读.md;写正稿的占比数以这一份为准
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_read_files.py --stats --guide 景元饮月双龙吟 --progress .temp/tracking/currency-war/autonomous/某个任务文件夹/景元饮月双龙吟/进度.md
  # 把这一篇已经细读完的各帖的结尾第一章「这一帖要改正稿什么」汇成一份。只有这一篇以前有别人细读过几帖的时候才要,派活以前出一次
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_read_files.py --endings --guide 景元饮月双龙吟
  # 已有的细读文件只把开头的材料换成最新的(榜单重新拉取以后、这个脚本改了材料块以后用),正文和结尾两章原样不动
  uv run python skills/sr-od-dev-currency-war/scripts/gen_plaza_read_files.py --refresh

已经写好正文的细读文件不覆盖:再带 --guide 运行,只往头部「属于哪篇阵容攻略」那一行加上自己。
--force 会重新生成,写过的正文会丢。
"""
import argparse
import json
import pathlib
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

# 本脚本在 skills/sr-od-dev-currency-war/scripts/ 下,往上数三层是项目根目录。挪了位置要跟着改这一行。
ROOT = pathlib.Path(__file__).resolve().parents[3]
PLAZA = ROOT / '.debug' / 'game_data' / 'currency_war' / 'plaza'
DIGEST_DIR = PLAZA / 'reading_notes_v47'
RANKING_FILES = ('lineups_Hot.jsonl', 'lineups_HotHard.jsonl')
TRACKING_DIR = ROOT / '.temp' / 'tracking' / 'currency-war'
DEFAULT_SEASON = '入画奇航'
READ_DIR_NAME = '攻略细读'
LIST_NAME = '_清单.md'
# 统计文件的名字:清单里算进同一篇阵容攻略的帖,谁出场最多、名单相同的归成组。数由这里统一算,细读的人不自己数。
STATS_PREFIX = '_统计-'
# 结尾第一章汇编的名字:一篇攻略里已经细读完的各帖,「这一帖要改正稿什么」汇成一份,给接手细读的人读。
ENDINGS_PREFIX = '_结尾第一章-'
# 细读完以后只按读过的帖再算的那份统计,文件名加这个后缀,不和开工时那一份混在一起。
STATS_READ_SUFFIX = '-细读'
# 「读的顺序」最多排这么多帖。一篇读得再多,对写打法没有新增;比细读的上限留出余量,给不属于这一篇、读的时候会被跳过的帖。
CANDIDATE_MAX = 150
CN = timezone(timedelta(hours=8))
# 现在的版本。逐帖摘要、分篇清单、篇首使用占比的分母都只算这个版本的攻略帖。
CURRENT_VERSION = '4.7'
# tourn_detail.create_by_env 的取值:玩家发的帖。官方演示帖是别的值,不算进攻略帖的统计(用户 2026-11-26 定)。
PLAYER_ENV = 'TournLineupEnv_Default'
# 一档不到这么多帖,并进「其它」那一档。
SMALL_BUCKET = 3
# 「角色在各档里的出现率」那张表,只列整篇里出现在这么多比例以上帖里的角色。
MATRIX_MIN_SHARE = 0.1
# 统计里开局、中期的羁绊人数,只列有这么多帖以上的。
STAGE_TRAIT_MIN = 10

# 逐帖摘要和原始记录里三个阶段的名字,以及这里的中文叫法。
STAGES = ('Early', 'Middle', 'Final')
STAGE_CN = {'Early': '开局', 'Middle': '中期', 'Final': '终局'}
# 原始记录里每个角色的 front_back_type 取值,叫法同必读文档「玩法基础」里的「站位」那条。
# 它和查询工具 cw_char_lookup 的 position 是同一个口径。
STAND_CN = {'Front': '只能站前台', 'Back': '只能站后台', 'Common': '两边都能站'}

# 正文照阵容攻略的固定结构分章(阵容攻略怎么写 第 1.4 节)。
BODY_CHAPTERS = (
    '核心机制',
    '终局上了谁',
    '运营节奏',
    '对这个阵容有特殊好处的星徽',
    '手动战斗的可提升点',
    '贯穿一局的几件事',
    '对这个阵容有利、有害的东西',
)
# 结尾两章。要实机的事、规范装不下的内容,同一个子 agent 读一路会记出很多条,散在各帖里收不拢,
# 所以各记一份线下的汇总,不写进细读文件。
ENDING_CHAPTERS = (
    '这一帖要改正稿什么',
    '拿不准的',
)

# 正文章节的标题行。开头的材料和正文以它分界;--refresh 只换它以前的部分。
BODY_MARK = '## 正文'
# 原始记录里每个角色有两格装备(first_equipments / second_equipments)、两格主角光环(first_spot_lights / second_spot_lights)。
# 页面上的叫法:first 是「优选」,second 是「次选」。
SLOTS = ('first', 'second')
SLOT_CN = {'first': '优选', 'second': '次选'}
NONE = '-'
STAR_CATEGORY = '星徽'  # 装备条目 category_name 的取值之一
GUIDE_LINE_PREFIX = '- 属于哪篇阵容攻略的哪一种打法：'
# 写文件一律用 LF 换行。细读文件和清单是子 agent 用编辑工具往里写正文的,Windows 换行会让它匹配不上旧文本,
# 实测它为处理换行符多花了四次请求。pathlib 默认按系统换行写,所以要显式给。
LF = '\n'
EMPTY_BELONG = '（还没定；定了写在这里）'
LIST_TITLE = '# 攻略帖清单'
LIST_INTRO = '记这个赛季的攻略帖算进了哪篇阵容攻略的哪一种打法。「为什么算」由做聚类的人写。'
LIST_HEADER = '| 攻略 id | 标题 | 在逐帖摘要里 | 算进哪篇阵容攻略 | 哪一种打法 | 为什么算 |'
LIST_RULE = '|---|---|---|---|---|---|'


@dataclass
class DigestEntry:
    """逐帖摘要里的一帖。"""

    guide_id: str  # 攻略 id:标题行最后括号里的 8 位
    batch: int  # 逐帖摘要的第几批(文件名里的 R<几>)
    index: int  # 这一批里的第几帖,从 1 起
    title: str
    lines: list[str] = field(default_factory=list)  # 标题行在内,这一帖的全部行,原样
    rosters: dict[str, str] = field(default_factory=dict)  # 阶段名 → 名单那一行冒号后面的内容
    traits: dict[str, str] = field(default_factory=dict)  # 阶段名 → 羁绊那一行的内容
    gear_line: str = ''  # 「Final装备」那一行冒号后面的内容

    def names_by_stage(self) -> dict[str, list[str]]:
        """各阶段的名单,只留名字,按阶段名排序好,用来和原始记录比。"""
        result: dict[str, list[str]] = {}
        for stage in STAGES:
            result[stage] = sorted(plain(token_parts(token)[0]) for token in digest_tokens(self.rosters.get(stage, '')))
        return result


@dataclass
class RawPost:
    """榜单文件里的一条攻略原始记录。"""

    ranking: str  # 榜单文件名
    index: int  # 在这个文件里的第几条,从 1 起
    record: dict

    @property
    def stages(self) -> list[dict]:
        return (self.record.get('tourn_detail') or {}).get('role_stages') or []

    def signature(self) -> dict[str, list[tuple[str, int]]]:
        """各阶段的(名字, 星级),按阶段名排好。两条记录这个一样,就是同一个版本的阵容。"""
        result: dict[str, list[tuple[str, int]]] = {}
        for stage in self.stages:
            stage_name = str(stage.get('stage', ''))
            result[stage_name] = sorted((plain(role.name), role.star) for role in stage_roles(stage))
        return result

    def where(self) -> str:
        return f'{self.ranking} 第 {self.index} 条'


@dataclass
class RoleRow:
    """原始记录里一个阶段上的一名角色。"""

    name: str
    cost: int  # 费用(记录里的 rarity)
    star: int  # 星级
    is_carry: bool  # 作者标的打伤害
    stand: str  # front_back_type
    row: str  # 记录里排在哪一栏:front / back


def split_title_line(line: str) -> tuple[int, str, str] | None:
    """拆逐帖摘要的标题行「=== 3. 标题 (8位id)」。不是这个样子返回 None。"""
    body = line[len('=== '):]
    if not body.endswith(')'):
        return None
    dot = body.find('. ')
    if dot < 0 or not body[:dot].isdigit():
        return None
    rest = body[dot + 2:-1]
    paren = rest.rfind(' (')
    if paren < 0:
        return None
    return int(body[:dot]), rest[:paren], rest[paren + 2:]


def parse_digest(path: pathlib.Path) -> list[DigestEntry]:
    """读一批逐帖摘要。"""
    batch = int(path.name.split('-')[0][1:])
    entries: list[DigestEntry] = []
    current: DigestEntry | None = None
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.startswith('=== '):
            parts = split_title_line(line)
            current = None
            if parts is not None:
                current = DigestEntry(parts[2], batch, parts[0], parts[1])
                entries.append(current)
            continue
        if current is None:
            continue
        current.lines.append(line)
        for stage in STAGES:
            prefix = f'{stage}: '
            # 「Early: -」是这一阶段没有名单。
            if line.startswith(prefix) and line[len(prefix):].strip() != '-':
                current.rosters[stage] = line[len(prefix):].strip()
            # 羁绊行紧跟在名单行后面,归给刚读到名单的那个阶段。
            trait_prefix = '  羁绊: '
            if line.startswith(trait_prefix) and stage in current.rosters and stage not in current.traits:
                current.traits[stage] = line[len(trait_prefix):].strip()
        gear_prefix = 'Final装备: '
        if line.startswith(gear_prefix):
            current.gear_line = line[len(gear_prefix):].strip()
    return entries


def load_digest_index() -> dict[str, list[DigestEntry]]:
    """全部批次的逐帖摘要,按攻略 id 归在一起。同一帖出现在两批里,列表里有两项。"""
    index: dict[str, list[DigestEntry]] = {}
    paths = sorted(DIGEST_DIR.glob('R*-digest.txt'), key=lambda item: int(item.name.split('-')[0][1:]))
    for path in paths:
        for entry in parse_digest(path):
            index.setdefault(entry.guide_id, []).append(entry)
    return index


def iter_raw_posts(wanted: set[str] | None = None):
    """一条一条读两份榜单文件。给了 wanted 只交出攻略 id 在里面的;两份文件都读到尾,同一帖有几条记录能看出来。"""
    for name in RANKING_FILES:
        path = PLAZA / name
        if not path.exists():
            continue
        with path.open(encoding='utf-8') as handle:
            for index, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                record = json.loads(line)
                if wanted is None or str(record.get('id', ''))[:8] in wanted:
                    yield RawPost(name, index, record)


def stage_roles(stage: dict) -> list[RoleRow]:
    """一个阶段上的全部角色,先前排一栏,再后排一栏,各按记录里的顺序。"""
    rows: list[RoleRow] = []
    for key, row in ('front_roles', 'front'), ('back_roles', 'back'):
        for role in stage.get(key) or []:
            rows.append(RoleRow(
                name=canon(str(role.get('name', ''))),
                cost=int(role.get('rarity') or 0),
                star=int(role.get('star') or 0),
                is_carry=bool(role.get('is_carry')),
                stand=str(role.get('front_back_type', '')),
                row=row,
            ))
    return rows


def canon(name: str) -> str:
    """名字写成正名:原始记录和逐帖摘要里名字中间的点是「•」(U+2022),游戏里的正名是「·」(U+00B7),和查询工具、
    其它生成器的归一规则一致。写进文件的名单表格、终局装备、统计都用正名;照抄的原文不动。"""
    return name.replace('•', '·')


def plain(name: str) -> str:
    """去掉名字中间的点。材料里「·」「•」两种写法都有,比名字的时候统一掉。"""
    return name.replace('·', '').replace('•', '').strip()


def digest_tokens(roster: str) -> list[str]:
    return [token.strip() for token in roster.split(' / ') if token.strip()]


def token_parts(token: str) -> tuple[str, str, str, str]:
    """「景元(r1★3【C】,后)」→ (名字, 费用, 星级, 括号里的前/后)。"""
    name = token.split('(')[0].strip()
    inner = token[token.find('(') + 1:token.rfind(')')] if '(' in token else ''
    detail, _, label = inner.rpartition(',')
    cost, _, star = detail.replace('【C】', '').partition('★')
    return name, cost.lstrip('r'), star, label


def format_date(stamp: object) -> str:
    """榜单记录里的时间戳(秒)换成北京时间日期;没有或者不是数字,写「未知」。"""
    try:
        return datetime.fromtimestamp(int(str(stamp)), tz=CN).strftime('%Y-%m-%d')
    except (TypeError, ValueError, OSError, OverflowError):
        return '未知'


def edited_at(post: RawPost) -> int:
    """记录的最后编辑时间(秒级时间戳);没有或者不是数字,当 0。"""
    try:
        return int(post.record.get('last_edit') or 0)
    except (TypeError, ValueError):
        return 0


def latest_post(entry: DigestEntry, posts: list[RawPost]) -> RawPost | None:
    """这一帖用哪一条原始记录:最后编辑时间最新的那一条。作者后来改过阵容的,两个榜单里会各留一个版本,取新的。

    攻略 id 前 8 位相同的两篇不同攻略会混在 posts 里(前 8 位是发帖秒数的编码,同一秒发的两篇相同)。
    这时先只留标题和逐帖摘要一样的那几条;标题也对不上,再留三份名单和逐帖摘要对得上的那几条。
    """
    if not posts:
        return None
    titled = [post for post in posts if str(post.record.get('title') or '') == entry.title]
    if not titled:
        titled = [post for post in posts if names_match(entry, post)]
    return max(titled or posts, key=edited_at)


def names_match(entry: DigestEntry, post: RawPost) -> bool:
    """原始记录的三份名单和逐帖摘要逐个名字都对得上(不管顺序)。"""
    expected = entry.names_by_stage()
    actual = post.signature()
    return all(expected.get(stage, []) == [name for name, _ in actual.get(stage, [])] for stage in STAGES)


def group_posts(wanted: set[str]) -> dict[str, list[RawPost]]:
    """两份榜单文件读一遍,按攻略 id 前 8 位归组。同一帖在两份榜单里各有一条时,这个 id 下面有两条。"""
    grouped: dict[str, list[RawPost]] = {}
    for post in iter_raw_posts(wanted):
        grouped.setdefault(str(post.record.get('id', ''))[:8], []).append(post)
    return grouped


def latest_records(version: str) -> dict[str, dict]:
    """榜单文件里这个版本的全部攻略,攻略 id 前 8 位 → 最后编辑时间最新的那条记录。"""
    best: dict[str, dict] = {}
    for post in iter_raw_posts():
        record = post.record
        if (record.get('tourn_detail') or {}).get('rpg_game_big_version') != version:
            continue
        guide_id = str(record.get('id', ''))[:8]
        held = best.get(guide_id)
        if held is None or edited_at(post) > int(held.get('last_edit') or 0):
            best[guide_id] = record
    return best


_player_posts: dict[str, dict] = {}


def player_records() -> dict[str, dict]:
    """玩家发的攻略帖(这个版本,不算官方演示帖),攻略 id 前 8 位 → 记录,数一次留着用。

    篇首「使用占比」的分母、分篇清单的门槛都用它。数据重新拉取以后篇数会变,所以运行时数,不写死。"""
    if not _player_posts:
        _player_posts.update({guide_id: record for guide_id, record in latest_records(CURRENT_VERSION).items()
                              if (record.get('tourn_detail') or {}).get('create_by_env') == PLAYER_ENV})
    return _player_posts


def record_stage(record: dict, stage_name: str) -> dict:
    """一条原始记录里某个阶段的内容;没有给空的。"""
    for stage in (record.get('tourn_detail') or {}).get('role_stages') or []:
        if str(stage.get('stage', '')) == stage_name:
            return stage
    return {}


def record_roles(stage: dict) -> list[dict]:
    """一个阶段上全部角色的原始条目,先前排一栏,再后排一栏。"""
    return list(stage.get('front_roles') or []) + list(stage.get('back_roles') or [])


def item_names(items: list[dict] | None, key: str, sep: str) -> str:
    """一串条目里某个字段拼起来;一件都没有写「-」。"""
    return sep.join(str(item.get(key) or '') for item in items or []) or NONE


def invest_names(detail: dict) -> str:
    """投资策略的名字:优选、次选接在一起(逐帖摘要的写法)。没有写「-」。"""
    items = list(detail.get('first_fight_augments') or []) + list(detail.get('second_fight_augments') or [])
    return '、'.join(str(item.get('name') or '') for item in items) or NONE


def trait_line(stage: dict) -> str:
    """「连击x4@4档; 召唤x2@2档」:人数取记录里的,档位取已激活的最高一层。"""
    parts: list[str] = []
    for trait in stage.get('traits') or []:
        layers = [layer.get('layer', 0) for layer in trait.get('layers') or [] if layer.get('is_activated')]
        parts.append(f"{trait.get('trait_name', '')}x{trait.get('current_role_count', 0)}@{max(layers, default=0)}档")
    return '; '.join(parts)


def tag_line(record: dict) -> str:
    """「use=… carries=… 节奏=… 合成首选=… 基础件=…」:使用数、终局带打伤害标记的角色、记录里的节奏标签、
    「进阶装备优先度」和「简易装备优先度」。逐帖摘要每帖都有这一行,统计也从这一行数。"""
    detail = record.get('tourn_detail') or {}
    final = record_stage(record, 'Final')
    interact = (record.get('game_data') or {}).get('recent_interact') or {}
    carries = '/'.join(canon(str(role.get('name') or '')) for role in record_roles(final) if role.get('is_carry')) or NONE
    return (
        f"use={interact.get('use') or '0'} carries={carries} 节奏={item_names(detail.get('labels'), 'text', '/')} "
        f"合成首选={item_names(detail.get('order_compose'), 'name', '/')} 基础件={item_names(detail.get('order_basic'), 'name', '/')}"
    )


def description_lines(record: dict) -> list[str]:
    """作者写的说明:第一行「描述: …」,后面的行每行前面缩进四个空格。没有说明写「(无描述)」。"""
    description = str(record.get('description') or '').strip()
    body = description.split('\n') if description else ['(无描述)']
    return ['描述: ' + body[0]] + ['    ' + line for line in body[1:]]


def digest_lines(record: dict) -> list[str]:
    """逐帖摘要里名单以前的那几行:使用数和标签那一行、终局羁绊的名字、投资策略和门户、作者写的说明。"""
    detail = record.get('tourn_detail') or {}
    final = record_stage(record, 'Final')
    return [
        tag_line(record),
        'Final羁绊: ' + item_names(final.get('traits'), 'trait_name', '、'),
        '投资|门户: ' + invest_names(detail) + ' | 门户: ' + item_names(detail.get('portals'), 'title', '、'),
        *description_lines(record),
    ]


def names_cn(items: list[dict] | None, key: str) -> str:
    """一串条目里某个字段用顿号接起来;一件都没有写「没有」。"""
    return '、'.join(str(item.get(key) or '') for item in items or []) or '没有'


def record_facts(record: dict) -> list[str]:
    """「作者写的说明」那一块的条目,一样一条:使用数、终局带打伤害标记的角色、节奏标签、合成首选、基础件首选、
    终局羁绊、投资策略(优选和次选)、作者推荐的投资环境,最后是作者写的说明。

    原始记录里的字段名和取值有英文、有代号(例:use、carries、portals)。这里都写成中文,
    读的人对着中文就能懂,不用再去猜字段名。"""
    detail = record.get('tourn_detail') or {}
    final = record_stage(record, 'Final')
    interact = (record.get('game_data') or {}).get('recent_interact') or {}
    carries = '、'.join(canon(str(role.get('name') or '')) for role in record_roles(final) if role.get('is_carry')) or '没有'
    out = [
        f'- 使用数：{interact.get("use") or 0}',
        f'- 终局带打伤害标记的角色：{carries}',
        f'- 节奏标签：{names_cn(detail.get("labels"), "text")}',
        f'- 合成首选（进阶装备）：{names_cn(detail.get("order_compose"), "name")}',
        f'- 基础件首选（简易装备）：{names_cn(detail.get("order_basic"), "name")}',
        f'- 终局羁绊：{names_cn(final.get("traits"), "trait_name")}',
        f'- 投资策略，优选：{names_cn(detail.get("first_fight_augments"), "name")}',
        f'- 投资策略，次选：{names_cn(detail.get("second_fight_augments"), "name")}',
        f'- 作者推荐的投资环境：{names_cn(detail.get("portals"), "title")}',
    ]
    description = str(record.get('description') or '').strip()
    if description:
        out.append('- 作者写的说明：')
        out.extend(f'  > {line}' for line in description.split('\n'))
    else:
        out.append('- 作者写的说明：没有')
    return out


def trait_text_cn(stage: dict) -> str:
    """一个阶段的羁绊写成一句中文:「持续伤害 3 人，已激活 3 档；仙舟舰队 2 人，没有激活的档位」。
    人数和档位都照原始记录:人数是在场的角色数,档位取已激活的最高一层。"""
    parts: list[str] = []
    for trait in stage.get('traits') or []:
        layers = [layer.get('layer', 0) for layer in trait.get('layers') or [] if layer.get('is_activated')]
        top = max(layers, default=0)
        parts.append(f"{trait.get('trait_name', '')} {trait.get('current_role_count', 0)} 人，"
                     + (f'已激活 {top} 档' if top else '没有激活的档位'))
    return '；'.join(parts)


def gear_line(final: dict) -> str:
    """「丹恒•饮月=动能激发剑+斩首行动; 星期日=闪光手榴弹」:逐帖摘要里终局装备那一行,每个角色的两格接在一起。"""
    parts: list[str] = []
    for role in record_roles(final):
        gears = [str(item.get('name') or '') for slot in SLOTS for item in role.get(f'{slot}_equipments') or []]
        if gears:
            parts.append(f"{role.get('name', '')}=" + '+'.join(gears))
    return '; '.join(parts) or NONE


def slot_items(role: dict, kind: str, slot: str) -> list[dict]:
    """角色条目里的一格。kind 是 equipments(装备)或 spot_lights(主角光环),slot 是 first(优选)或 second(次选)。"""
    return list(role.get(f'{slot}_{kind}') or [])


def gear_text(items: list[dict]) -> str:
    """一格装备写成「名字（类别）、名字（类别）」;这一格是空的写「没有」。"""
    parts = [f"{item.get('name', '')}（{item.get('category_name')}）" if item.get('category_name') else str(item.get('name') or '')
             for item in items]
    return '、'.join(part for part in parts if part) or '没有'


def gear_block(final: dict) -> list[str]:
    """终局装备,一个角色一行,分优选和次选。没有装备的角色不列;一件装备都没有写明。"""
    out: list[str] = []
    for role in record_roles(final):
        if not any(slot_items(role, 'equipments', slot) for slot in SLOTS):
            continue
        parts = [f'{SLOT_CN[slot]} {gear_text(slot_items(role, "equipments", slot))}' for slot in SLOTS]
        out.append(f"- {canon(str(role.get('name') or ''))}：" + '；'.join(parts))
    return out or ['这一帖的终局名单里没有装备。']


def aura_text(items: list[dict]) -> str:
    return '、'.join(str(item.get('name') or '') for item in items) or '没有'


def aura_block(final: dict) -> list[str]:
    """作者给终局名单里每个角色列的主角光环,一个角色一行,分优选和次选。只写名字,效果原文不在这里。"""
    out: list[str] = []
    for role in record_roles(final):
        if not any(slot_items(role, 'spot_lights', slot) for slot in SLOTS):
            continue
        parts = [f'{SLOT_CN[slot]} {aura_text(slot_items(role, "spot_lights", slot))}' for slot in SLOTS]
        out.append(f"- {canon(str(role.get('name') or ''))}：" + '；'.join(parts))
    return out or ['这一帖的终局名单里没有主角光环。']


def star_count(final: dict) -> int:
    """终局名单里星徽装备一共有几件(优选、次选都算,同名的不合并)。"""
    return sum(1 for role in record_roles(final) for slot in SLOTS
               for item in slot_items(role, 'equipments', slot) if item.get('category_name') == STAR_CATEGORY)


def compare_names(digest_names: list[str], raw_names: list[str]) -> str:
    """两份名单比名字(名字中间的点不比),对不上时返回一句核对结果,一样时返回空串(一样的不用写出来)。写出来用原始记录里带点的名字。"""
    digest_side = {plain(name) for name in digest_names}
    raw_side = {plain(name) for name in raw_names}
    if digest_side == raw_side:
        return ''
    shown = {plain(name): canon(name) for name in list(digest_names) + list(raw_names)}
    only_digest = '、'.join(shown[name] for name in sorted(digest_side - raw_side)) or '无'
    only_raw = '、'.join(shown[name] for name in sorted(raw_side - digest_side)) or '无'
    return (f'和逐帖摘要核对：对不上。只在逐帖摘要里的：{only_digest}；只在原始记录里的：{only_raw}。'
            '（逐帖摘要可能是作者改阵容以前的版本，也可能抄错了；以原始记录为准。）')


def build_header(
    entry: DigestEntry,
    entries: list[DigestEntry],
    posts: list[RawPost],
    post: RawPost | None,
    season: str,
    belong: str,
) -> list[str]:
    """头部。作者、日期、榜单取自挑中的那条原始记录;逐帖摘要里出现几次、榜单里有几条,都写出来。"""
    out: list[str] = []
    record = post.record if post is not None else {}
    full_id = str(record.get('id', ''))
    out.append(f'- 攻略 id：{entry.guide_id}' + (f'（完整 id {full_id}）' if full_id else ''))
    # 标题照原始记录的:作者后来改过标题的帖,逐帖摘要里是旧的。
    out.append(f'- 标题：{record.get("title") or entry.title}')
    if post is None:
        out.append('- 作者账号、发布日期、来源榜单：原始记录里没找到这一帖，待查。')
    else:
        nickname = str(record.get('nickname') or '未知')
        account = str(record.get('account_uid') or '未知')
        out.append(f'- 作者账号：{nickname}（账号 {account}）')
        out.append(f'- 发布日期：{format_date(record.get("created_at"))}（最后编辑 {format_date(record.get("last_edit"))}）')
    places = [item.where() for item in posts]
    out.append('- 来源榜单：' + ('；'.join(places) if places else '没找到'))
    if len(posts) > 1 and len({json.dumps(item.signature(), ensure_ascii=False) for item in posts}) > 1:
        edited = format_date(post.record.get('last_edit')) if post is not None else '未知'
        out.append(f'  - 这几条记录的阵容内容不一样（作者改过）。这里照 {post.where() if post else "第一条"}抄，它最后编辑于 {edited}。')
    detail = record.get('tourn_detail') or {}
    season_id = str(detail.get('season_id') or '')
    out.append(f'- 赛季：{season}' + (f'（记录里的赛季编号 {season_id}）' if season_id else ''))
    if post is not None:
        out.append('- 有没有标「适用超频博弈」：' + ('标了' if detail.get('support_hard') else '没标'))
        # 带没带星徽看终局名单里实际有没有星徽装备。记录里另有一个带星徽标记(has_change_equip),
        # 它说没带的帖里有一小部分名单里其实有星徽装备,两边对不上时在这里写明。
        count = star_count(record_stage(record, 'Final'))
        text = f'带了（终局名单里有 {count} 件星徽装备）' if count else '没带'
        if bool(detail.get('has_change_equip')) != bool(count):
            text += '（记录里的带星徽标记和名单对不上：标记是' + ('带了' if detail.get('has_change_equip') else '没带') + '）'
        out.append(f'- 阵容里带星徽：{text}')
    places = [f'第 {item.batch} 批第 {item.index} 帖' for item in entries]
    note = '' if len(entries) == 1 else f'（同一帖出现了 {len(entries)} 次，这里照{places[0]}）'
    out.append('- 在逐帖摘要里：' + '；'.join(places) + note)
    out.append(f'{GUIDE_LINE_PREFIX}{belong}')
    return out


def summary_lines(entry: DigestEntry) -> list[str]:
    """细读文件里照抄的那一块:逐帖摘要里除了三份名单、羁绊档位、终局装备以外的行。

    名单和装备在文件后面单独成节(表格更准),这里不再抄一遍。两处挨着放、说法又像
    (摘要里名字后面括号里的「前 / 后」说的是角色自己的站位,不是记录里排在哪一栏),
    细读的人实测看混过:照括号里的「后」把一个排在前排的角色写成了站后排。"""
    result: list[str] = []
    skip_trait = False
    for line in entry.lines:
        if line.startswith('# '):
            # 逐帖摘要文件每个批次末尾有一行「# 汇总: …」,只有这一批最后一帖的条目会把它带进来,不是作者写的。
            continue
        if line.startswith(('Early: ', 'Middle: ', 'Final: ', 'Final装备: ')):
            skip_trait = True
            continue
        if skip_trait and line.startswith('  羁绊: '):
            skip_trait = False
            continue
        skip_trait = False
        result.append(line)
    while result and not result[-1].strip():
        result.pop()
    return result


def build_document(
    entry: DigestEntry,
    entries: list[DigestEntry],
    posts: list[RawPost],
    season: str,
    belong: str,
) -> str:
    """拼出一份细读文件的全部内容。原始记录没找到的时候,开头的材料退回照逐帖摘要抄,主角光环写不了。

    文件里只放材料和章节标题,不写给细读的人看的说明。列名是什么意思、第一行不是作者原话这类话写在任务书里;
    任务书里有的内容这里不写(用户定)。"""
    post = latest_post(entry, posts)
    record = post.record if post is not None else {}
    out: list[str] = []
    out.append(f'# 细读：{record.get("title") or entry.title}')
    out.append('')
    out.append('## 头部')
    out.append('')
    out.extend(build_header(entry, entries, posts, post, season, belong))
    out.append('')
    if post is None:
        out.append('## 作者写的说明，和逐帖摘要的其它内容（照逐帖摘要抄）')
        out.append('')
        out.append('原始记录里没找到这一帖，这一块照逐帖摘要抄。')
        out.append('')
        out.append('```text')
        out.extend(summary_lines(entry))
        out.append('```')
    else:
        out.append('## 作者写的说明，和这一帖的其它信息（照原始记录抄）')
        out.append('')
        out.extend(record_facts(record))
    out.append('')
    out.append('## 三份上场名单')
    if post is not None:
        for stage in post.stages:
            stage_name = str(stage.get('stage', ''))
            rows = stage_roles(stage)
            out.append('')
            out.append(f'### {STAGE_CN.get(stage_name, stage_name)}（{stage_name}）')
            out.append('')
            if rows:
                out.append('| 角色 | 费用 | 星级 | 打伤害 | 作者排在哪一排 |')
                out.append('|---|---|---|---|---|')
                for role in rows:
                    carry = '【C】' if role.is_carry else ''
                    out.append(f'| {role.name} | {role.cost} | {role.star} 星 | {carry} | {"前排" if role.row == "front" else "后排"} |')
            else:
                out.append('这一阶段记录里没有人。')
            # 羁绊的人数和档位照原始记录:作者后来改过阵容的帖,逐帖摘要里是旧的。
            # 表格后面先空一行,不然有的阅读器把羁绊这一行当成表格的最后一行。
            line = trait_text_cn(stage)
            if line:
                out.append('')
                out.append(f'羁绊：{line}')
            check = compare_names([token_parts(token)[0] for token in digest_tokens(entry.rosters.get(stage_name, ''))],
                                  [role.name for role in rows])
            if check:
                out.append('')
                out.append(check)
    else:
        for stage_name in STAGES:
            out.append('')
            out.append(f'### {STAGE_CN[stage_name]}（{stage_name}）')
            out.append('')
            out.append(f'逐帖摘要：{entry.rosters.get(stage_name, "没有名单")}')
            if stage_name in entry.traits:
                out.append(f'羁绊：{entry.traits[stage_name]}')
    out.append('')
    if post is None:
        out.append('## 终局装备（照逐帖摘要抄）')
        out.append('')
        out.append('原始记录里没找到这一帖，这里分不开优选和次选，也没有类别。')
        if not entry.gear_line:
            out.append('逐帖摘要里没有这一行。')
        for part in entry.gear_line.split('; '):
            part = part.strip()
            if not part:
                continue
            who, equal, gear = part.partition('=')
            out.append(f'- {canon(who.strip())}：' + '、'.join(gear.split('+')) if equal else f'- {canon(part)}')
        out.append('')
        out.append('## 主角光环')
        out.append('')
        out.append('原始记录里没找到这一帖，这一块写不了。')
    else:
        final = record_stage(record, 'Final')
        out.append('## 终局装备（照原始记录抄）')
        out.append('')
        out.extend(gear_block(final))
        out.append('')
        out.append('## 主角光环（照原始记录抄）')
        out.append('')
        out.extend(aura_block(final))
    out.append('')
    out.append(BODY_MARK)
    for number, chapter in enumerate(BODY_CHAPTERS, start=1):
        out.append('')
        out.append(f'### {number}. {chapter}')
        out.append('')
        out.append('- 作者说的：')
        out.append('- 按游戏原文推的：')
    out.append('')
    out.append('## 结尾两章')
    for number, chapter in enumerate(ENDING_CHAPTERS, start=1):
        out.append('')
        out.append(f'### {number}. {chapter}')
        out.append('')
    return '\n'.join(out) + '\n'


def add_belong_line(path: pathlib.Path, belong: str, replace: bool = False) -> str:
    """已经有的细读文件只改头部「属于哪篇阵容攻略」那一行,别的一个字不动。

    replace 是换归属:原来写的篇名直接换成这一篇(写过的正文留着)。不给 replace 时是追加「也属于」。
    """
    lines = path.read_text(encoding='utf-8').split('\n')
    for number, line in enumerate(lines):
        if not line.startswith(GUIDE_LINE_PREFIX):
            continue
        current = line[len(GUIDE_LINE_PREFIX):]
        if belong in current:
            return '头部已经写着这一篇，没改。'
        if replace:
            lines[number] = GUIDE_LINE_PREFIX + belong
            result = f'头部原来写的是{current.strip()}，换成了这一篇。'
        elif current.strip() == EMPTY_BELONG:
            lines[number] = GUIDE_LINE_PREFIX + belong
            result = '头部原来是「还没定」，填上了这一篇。'
        else:
            lines[number] = line + '；也属于' + belong
            result = '头部加上了这一篇。'
        path.write_text('\n'.join(lines), encoding='utf-8', newline=LF)
        return result
    return '文件里找不到头部「属于哪篇阵容攻略」那一行，没改。'


def upsert_list_row(list_path: pathlib.Path, entry: DigestEntry, guide: str, style: str, why: str = '',
                    replace: bool = False) -> str:
    """清单里按(攻略 id、阵容攻略)记一行。已有这一行就不动;「为什么算」没给就写待填,留给做聚类的人写。

    replace 是换归属:这个攻略 id 记在别的篇名下的行删掉,只留这一篇的行。一帖从一篇挪到另一篇时用
    (例:细读的人判断某一帖不算这一篇的打法)。不给 replace 时同一帖可以同时记在几篇下。
    """
    title = entry.title.replace('|', '｜')
    row = (f'| {entry.guide_id} | {title} | 第 {entry.batch} 批第 {entry.index} 帖 | {guide} | {style} '
           f'| {why or "（待填）"} |')
    if not list_path.exists():
        text = '\n'.join([LIST_TITLE, '', LIST_INTRO, '', LIST_HEADER, LIST_RULE, row, ''])
        list_path.write_text(text, encoding='utf-8', newline=LF)
        return '新建了清单，写入一行。'
    lines = list_path.read_text(encoding='utf-8').split('\n')
    removed = 0
    if replace:
        kept: list[str] = []
        for line in lines:
            if line.startswith(f'| {entry.guide_id} |') and f'| {guide} |' not in line:
                removed += 1
                continue
            kept.append(line)
        lines = kept
    for line in lines:
        if line.startswith(f'| {entry.guide_id} |') and f'| {guide} |' in line:
            if removed:
                list_path.write_text('\n'.join(lines), encoding='utf-8', newline=LF)
            return '清单里已有这一行，没改。' + (f'记在别的篇名下的 {removed} 行删掉了。' if removed else '')
    last = max(index for index, line in enumerate(lines) if line.startswith('|'))
    lines.insert(last + 1, row)
    list_path.write_text('\n'.join(lines), encoding='utf-8', newline=LF)
    return '清单里加了一行。' + (f'记在别的篇名下的 {removed} 行删掉了。' if removed else '')


@dataclass
class RoleStat:
    """统计里的一名角色:在这个阶段出现在几帖、几帖带着打伤害的标记、星级怎么分布、作者把他排在哪一排。"""
    name: str  # 写进文件的名字(带点)
    cost: int  # 费用
    stand: str  # 能站哪一边,中文
    carry: int = 0  # 带着打伤害标记的帖数
    stars: Counter[int] = field(default_factory=Counter)  # 星级 → 几帖
    front: int = 0  # 作者把他排在前排的帖数
    back: int = 0  # 作者把他排在后排的帖数

    @property
    def posts(self) -> int:
        """出现的帖数。"""
        return sum(self.stars.values())


def read_list_rows(list_path: pathlib.Path, guide: str) -> list[tuple[str, str, str]]:
    """清单里算进这一篇阵容攻略的全部行:(攻略 id, 哪一种打法, 在逐帖摘要里)。清单还没有就当没有。"""
    if not list_path.exists():
        return []
    rows: list[tuple[str, str, str]] = []
    for line in list_path.read_text(encoding='utf-8').split('\n'):
        cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
        if len(cells) >= 6 and cells[3] == guide and cells[0] != '攻略 id':
            rows.append((cells[0], cells[4], cells[2]))
    return rows


def digest_tag_line(entry: DigestEntry) -> str:
    """逐帖摘要里「use=… carries=… 节奏=… 合成首选=… 基础件=…」这一行;没有给空串。原始记录里找不到这一帖的时候才用它。"""
    for line in entry.lines:
        if line.startswith('use='):
            return line
    return ''


def parse_tags(line: str) -> dict[str, str]:
    """「use=… carries=… 节奏=… 合成首选=… 基础件=…」拆成各项。"""
    tags: dict[str, str] = {}
    for part in line.split():
        key, sep, value = part.partition('=')
        if sep:
            tags[key] = value
    return tags


def trait_counts(text: str) -> list[tuple[str, int]]:
    """羁绊那一行「连击x4@4档; 召唤x4@4档」拆成(名字, 人数)。"""
    result: list[tuple[str, int]] = []
    for part in text.split(';'):
        head, _, _ = part.strip().partition('@')
        name, _, count = head.strip().rpartition('x')
        if name.strip() and count.strip().isdigit():
            result.append((name.strip(), int(count)))
    return result


def stage_table(posts: dict[str, list[RoleRow]]) -> list[str]:
    """一个阶段的角色榜,按出现的帖数从多到少。"""
    stats: dict[str, RoleStat] = {}
    for roles in posts.values():
        for role in roles:
            item = stats.setdefault(plain(role.name), RoleStat(role.name, role.cost, STAND_CN.get(role.stand, role.stand)))
            item.carry += int(role.is_carry)
            item.stars[role.star] += 1
            if role.row == 'front':
                item.front += 1
            else:
                item.back += 1
    out = ['| 角色 | 费用 | 出现在几帖 | 带打伤害标记的帖数 | 星级（各几帖） | 作者排在前排的帖数 | 作者排在后排的帖数 | 能站哪一边 |',
           '|---|---|---|---|---|---|---|---|']
    ranked = sorted(stats.values(), key=lambda item: (-item.posts, item.cost, item.name))
    for item in ranked:
        stars = '、'.join(f'{star} 星 {count} 帖' for star, count in sorted(item.stars.items()))
        out.append(f'| {item.name} | {item.cost} | {item.posts} | {item.carry} | {stars} | {item.front} | {item.back} | {item.stand} |')
    return out


def counted(counter: Counter[str]) -> str:
    """「名字 几帖、名字 几帖」,帖数多的在前;是空的写「没有」。"""
    return '、'.join(f'{name} {count} 帖' for name, count in sorted(counter.items(), key=lambda item: (-item[1], item[0]))) or '没有'


def slot_counts(
    picked: list[tuple[DigestEntry, str, RawPost | None]],
    kind: str,
) -> tuple[dict[str, dict[str, Counter[str]]], dict[str, set[str]]]:
    """清单里的帖,终局名单里每个角色、每一格(优选、次选)挂着的东西各有几帖。kind 是 equipments 或 spot_lights。

    返回(角色 → 格 → 名字 → 几帖, 角色 → 有几帖挂了东西)。同一帖里同一个角色同一格中名字重复的,只算 1 帖。"""
    held: dict[str, dict[str, Counter[str]]] = {}
    posts: dict[str, set[str]] = {}
    for entry, _, post in picked:
        if post is None:
            continue
        for role in record_roles(record_stage(post.record, 'Final')):
            who = canon(str(role.get('name') or ''))
            for slot in SLOTS:
                for name in sorted({str(item.get('name') or '') for item in slot_items(role, kind, slot)}):
                    if name:
                        held.setdefault(who, {}).setdefault(slot, Counter())[name] += 1
                        posts.setdefault(who, set()).add(entry.guide_id)
    return held, posts


def pick_entries(list_path: pathlib.Path, guide: str) -> list[tuple[DigestEntry, str, RawPost | None]]:
    """清单里算进这一篇阵容攻略的帖,每一项是(逐帖摘要里的那一帖, 在逐帖摘要里的位置, 这一帖用的原始记录)。

    清单里同一个攻略 id 记了两行只算一帖;原始记录找不到的第三项是 None,照最后编辑时间最新的那一条取。
    统计用它:每一帖都照同一条原始记录算,和细读文件开头的材料同一个口径。"""
    index = load_digest_index()
    rows = read_list_rows(list_path, guide)
    posts_by_id = group_posts({guide_id for guide_id, _, _ in rows})
    picked: list[tuple[DigestEntry, str, RawPost | None]] = []
    seen: set[str] = set()
    for guide_id, _, where in rows:
        entries_here = index.get(guide_id, [])
        if not entries_here or guide_id in seen:
            continue
        seen.add(guide_id)
        entry = entries_here[0]
        picked.append((entry, where, latest_post(entry, posts_by_id.get(guide_id, []))))
    return picked


def build_stats(list_path: pathlib.Path, guide: str, progress: pathlib.Path | None = None) -> str:
    """一篇阵容攻略的统计:读的顺序、角色在各档里的出现率、记录里的节奏标签和两个标记、开局中期终局谁出场最多、
    终局羁绊、投资策略和投资环境、终局装备和主角光环(都分优选和次选)。只数出场多少,不代表哪种对。

    细读开工时读它知道全貌。给了 progress(线文件夹里的进度文件)就只算里面记了「已细读」的帖:
    那是细读完以后出的那一份,写正稿的占比数以它为准。"""
    picked = pick_entries(list_path, guide)
    rows = read_list_rows(list_path, guide)
    if progress is not None:
        read = {guide_id for guide_id, result in parse_progress(progress).items() if result == '已细读'}
        picked = [item for item in picked if item[0].guide_id in read]

    members: dict[str, dict[str, list[RoleRow]]] = {stage: {} for stage in STAGES}
    for entry, _, post in picked:
        if post is None:
            continue
        for raw_stage in post.stages:
            stage_name = str(raw_stage.get('stage', ''))
            if stage_name in members:
                roles = stage_roles(raw_stage)
                if roles:
                    members[stage_name][entry.guide_id] = roles
    with_raw = [(entry.guide_id, post.record) for entry, _, post in picked if post is not None]
    missing = [entry.guide_id for entry, _, post in picked if post is None]
    total = len(player_records())
    sizes: dict[str, Counter[int]] = {stage: Counter() for stage in STAGES}
    invest: dict[str, Counter[str]] = {'first': Counter(), 'second': Counter()}
    portals: Counter[str] = Counter()
    # 开局、中期各羁绊的人数:开局在打哪一路过渡、靠什么分阶段,要看它。终局的有后面单独一张表。
    stage_traits: dict[str, dict[str, Counter[int]]] = {'Early': {}, 'Middle': {}}
    for _, record in with_raw:
        detail = record.get('tourn_detail') or {}
        for slot in SLOTS:
            invest[slot].update(str(item['name']) for item in detail.get(f'{slot}_fight_augments') or [] if item.get('name'))
        portals.update(str(item['title']) for item in detail.get('portals') or [] if item.get('title'))
        for stage in STAGES:
            size = len(record_roles(record_stage(record, stage)))
            if size:
                sizes[stage][size] += 1
        for stage_name in ('Early', 'Middle'):
            for name, count, _ in trait_members(record, stage_name):
                stage_traits[stage_name].setdefault(name, Counter())[count] += 1

    # 档按主羁绊终局几人分。主羁绊几人往往就是不同的打法,所以拿它定先读谁:多数人用的那一档先读。
    main = main_trait(Counter(style for _, style, _ in rows), [record for _, record in with_raw])
    buckets = group_by_bucket(with_raw, main)
    overall: Counter[str] = Counter()
    shown_names: dict[str, str] = {}
    for _, record in with_raw:
        for role in record_roles(record_stage(record, 'Final')):
            name = canon(str(role.get('name') or ''))
            overall[plain(name)] += 1
            shown_names.setdefault(plain(name), name)
    bucket_counters: dict[str, Counter[str]] = {}
    for key, bucket in buckets:
        counter: Counter[str] = Counter()
        for _, record in bucket:
            for role in record_roles(record_stage(record, 'Final')):
                counter[plain(canon(str(role.get('name') or '')))] += 1
        bucket_counters[key] = counter

    percent = len(with_raw) * 100 / total if total else 0
    how = f'按主羁绊「{main}」终局几人分档' if main else '按终局上场人数分档'
    if progress is None:
        out = [f'# 《{guide}》的统计（清单里 {len(rows)} 行、{len(picked)} 帖，原始记录里找到 {len(with_raw)} 帖）', '',
               '> 脚本照清单和原始记录算的，给细读开工时通读用。只数出场多少，不代表哪种对。', '',
               f'- 帖数：{len(with_raw)} 帖，占玩家攻略帖 {total} 帖的 {percent:.1f}%（篇首「使用占比」只照这里的占比写，帖数不写进攻略）', '',
               '## 读的顺序', '',
               f'{how}。先读的最多 {CANDIDATE_MAX} 帖：各档按帖数的比例分名额，档里作者说明字数多的在前；'
               '各档再按名额的比例交错排进下面这一个名单。档只是先读谁后读谁的依据；同一档里的帖是不是同一种打法，读的时候还要再看。', '']
        ordered = candidate_order(with_raw, main)
        first = [guide_id for guide_id, _ in ordered]
        first_set = set(first)
        rest = [guide_id for guide_id, _ in with_raw if guide_id not in first_set]
        out.append(f'先读的（{len(first)} 帖，按这个顺序读）：' + ' '.join(first))
        if rest:
            out.append(f'排不进先读的、不细读的（{len(rest)} 帖）：' + ' '.join(rest))
        out.extend(['', '## 各档里有谁（对照用；先读谁后读谁以上面「读的顺序」为准）'])
        for key, bucket in buckets:
            out.extend(['', f'### {key}（{len(bucket)} 帖）', '', ' '.join(guide_id for guide_id, _ in bucket)])
        if missing:
            out.extend(['', '原始记录里没找到、没排进档的帖（下面的数不算它们的名单和装备）：' + ' '.join(missing)])
    else:
        out = [f'# 《{guide}》的统计（只算进度文件里记了「已细读」的 {len(picked)} 帖，原始记录里找到 {len(with_raw)} 帖）', '',
               '> 脚本照清单、原始记录和进度文件算的，细读完以后出。写正稿的占比数以这一份为准：装备是不是「一定要有」看这里过不过半，'
               '「通常」「常见」看这里。只数出场多少，不代表哪种对。', '',
               '- 篇首「使用占比」不照这一份写，照开工时那一份统计开头的那一行写。', '']
    out.append('')
    # 角色在各档里的出现率:主流是谁、哪一档里谁多见,看这张表。只列整篇里出现在 MATRIX_MIN_SHARE 以上帖里的角色。
    frequent = [name for name, count in overall.most_common() if count >= len(with_raw) * MATRIX_MIN_SHARE]
    out.extend(['## 角色在各档里的出现率', '',
                f'只列整篇里出现在 {MATRIX_MIN_SHARE:.0%} 以上帖里的角色。格子里是这个角色在这一档的帖里，出现在几成的帖里；'
                '「·」是一次也没有。'])
    if frequent:
        out.append('| 角色 | 整篇 | ' + ' | '.join(f'{key}（{len(bucket)} 帖）' for key, bucket in buckets) + ' |')
        out.append('|---|---|' + '---|' * len(buckets))
        for name in frequent:
            cells = ['·' if not bucket_counters[key][name] else f'{bucket_counters[key][name] * 100 // len(bucket)}%'
                     for key, bucket in buckets]
            out.append(f'| {shown_names[name]} | {overall[name] * 100 // len(with_raw)}% | ' + ' | '.join(cells) + ' |')
    out.append('')

    # 节奏标签、两样装备优先度是记录里的字段,不是作者写的说明;标题写明,免得被当成作者说的。
    out.append('## 记录里的节奏标签、两样装备优先度、两个标记（不是作者原话）')
    tags: dict[str, Counter[str]] = {}
    flags: Counter[str] = Counter()
    for entry, _, post in picked:
        # 原始记录里找不到的帖退回照逐帖摘要的那一行数。
        line = tag_line(post.record) if post is not None else digest_tag_line(entry)
        for key, value in parse_tags(line).items():
            if key != 'carries':
                tags.setdefault(key, Counter())[value] += 1
        if post is None:
            continue
        detail = post.record.get('tourn_detail') or {}
        flags['标了「适用超频博弈」' if detail.get('support_hard') else '没标「适用超频博弈」'] += 1
        flags['阵容里带星徽' if star_count(record_stage(post.record, 'Final')) else '阵容里没带星徽'] += 1
    for key in ('节奏', '合成首选', '基础件'):
        if key in tags:
            # 这一项写「-」的,是记录里没有填,不是作者的意思;写成「没写」。
            items = '、'.join(f'{"没写" if value.strip() in ("", "-") else value} {count} 帖' for value, count in tags[key].most_common())
            out.append(f'- {key}：{items}')
    # 合成首选、基础件上面是按整组数的,几十种组合各 1 帖,看不出单件有几帖;这里按单件再数一遍(一帖里有这一件就算 1 帖)。
    for key, record_key in (('合成首选', 'order_compose'), ('基础件', 'order_basic')):
        single: Counter[str] = Counter()
        for _, _, post in picked:
            if post is not None:
                single.update({str(item.get('name') or '') for item in (post.record.get('tourn_detail') or {}).get(record_key) or [] if item.get('name')})
        if single:
            out.append(f'- {key}按单件数（只列 3 帖以上的）：' + common_items(single))
    for name in ('标了「适用超频博弈」', '没标「适用超频博弈」', '阵容里带星徽', '阵容里没带星徽'):
        if flags[name]:
            out.append(f'- {name}：{flags[name]} 帖')
    out.append('')

    for stage in STAGES:
        posts = members[stage]
        out.append(f'## {STAGE_CN[stage]}（{stage}）（这一阶段有名单的 {len(posts)} 帖）')
        out.append('')
        if not posts:
            out.append('这一阶段没有名单。')
            out.append('')
            continue
        out.append('- 上场人数：' + '、'.join(f'{size} 人 {count} 帖' for size, count in sorted(sizes[stage].items(), reverse=True)))
        if stage in stage_traits:
            lines = [name + '：' + '、'.join(f'{count} 人 {times} 帖' for count, times in sorted(counts.items()))
                     for name, counts in sorted(stage_traits[stage].items(), key=lambda item: (-sum(item[1].values()), item[0]))
                     if sum(counts.values()) >= STAGE_TRAIT_MIN]
            if lines:
                out.append(f'- 羁绊的人数（只列 {STAGE_TRAIT_MIN} 帖以上的）：' + '；'.join(lines))
        groups: dict[str, list[str]] = {}
        for guide_id, roles in posts.items():
            key = '+'.join(sorted(plain(role.name) for role in roles))
            groups.setdefault(key, []).append(guide_id)
        # 比名字用去过点的,写出来用原名(带点)。
        display: dict[str, str] = {}
        for roles in posts.values():
            for role in roles:
                display.setdefault(plain(role.name), role.name)
        same = sorted(((len(ids_), names, ids_) for names, ids_ in groups.items() if len(ids_) >= 2), key=lambda item: -item[0])
        out.append('- 名单完全相同的帖：' + ('；'.join(
            f'{count} 帖（{"、".join(display.get(name, name) for name in names.split("+"))}：{" ".join(ids_)}）'
            for count, names, ids_ in same) if same else '没有'))
        counter: Counter[str] = Counter(plain(role.name) for roles in posts.values() for role in roles)
        half = (len(posts) + 1) // 2
        core = sorted((name for name, count in counter.items() if count >= half), key=lambda name: (-counter[name], name))
        out.append(f'- 出现在一半以上帖里的角色（至少 {half} 帖）：' + ('、'.join(f'{display[name]} {counter[name]} 帖' for name in core) if core else '没有'))
        out.append('')
        out.extend(stage_table(posts))
        out.append('')

    out.append('## 终局羁绊')
    out.append('')
    traits: dict[str, Counter[int]] = {}
    members: dict[str, Counter[str]] = {}
    for entry, _, post in picked:
        if post is None:
            pairs = [(name, count, []) for name, count in trait_counts(entry.traits.get('Final', ''))]
        else:
            pairs = trait_members(post.record, 'Final')
        for name, count, who in pairs:
            if name:
                traits.setdefault(name, Counter())[count] += 1
                if who:
                    members.setdefault(name, Counter()).update(who)
    out.append('| 羁绊 | 出现在几帖 | 人数（各几帖） | 成员（各几帖） |')
    out.append('|---|---|---|---|')
    for name, counts in sorted(traits.items(), key=lambda item: (-sum(item[1].values()), item[0])):
        out.append(f'| {name} | {sum(counts.values())} | ' + '、'.join(f'{count} 人 {times} 帖' for count, times in sorted(counts.items(), reverse=True))
                   + ' | ' + (counted(members[name]) if name in members else '逐帖摘要里没有记成员') + ' |')
    out.append('')
    # 投资策略、投资环境有一百多种,只出现一两帖的列出来只是干扰,只列 3 帖以上的。
    out.extend(['## 投资策略和投资环境（只列 3 帖以上的）', '',
                '- 投资策略，优选：' + common_items(invest['first']),
                '- 投资策略，次选：' + common_items(invest['second']),
                '- 作者推荐的投资环境：' + common_items(portals), ''])
    out.append('## 终局装备（分优选和次选）')
    out.append('')
    worn, worn_posts = slot_counts(picked, 'equipments')
    out.append('| 角色 | 有几帖给他装备 | 优选装备（几帖） | 次选装备（几帖） |')
    out.append('|---|---|---|---|')
    for who in sorted(worn_posts, key=lambda name: (-len(worn_posts[name]), name)):
        cells = [counted(worn.get(who, {}).get(slot, Counter())) for slot in SLOTS]
        out.append(f'| {who} | {len(worn_posts[who])} | ' + ' | '.join(cells) + ' |')
    out.append('')
    # 按装备再看一遍:这件装备整篇里有几帖出现、都给谁。上面那张表按角色排,要回答「整份阵容有没有这件装备」得自己加。
    out.append('按装备看：')
    out.append('')
    out.append('| 装备 | 有几帖出现 | 当优选（几帖；谁带，各几帖） | 当次选（几帖；谁带，各几帖） |')
    out.append('|---|---|---|---|')
    # wearers 反过来按装备排:这件装备在某一格里,各个角色各有几帖。
    wearers: dict[str, dict[str, Counter[str]]] = {}
    for who, slots in worn.items():
        for slot, counter in slots.items():
            for name, times in counter.items():
                wearers.setdefault(name, {}).setdefault(slot, Counter())[who] = times
    gear_posts: dict[str, dict[str, set[str]]] = {}
    for entry, _, post in picked:
        if post is None:
            continue
        for role in record_roles(record_stage(post.record, 'Final')):
            for slot in SLOTS:
                for name in {str(item.get('name') or '') for item in slot_items(role, 'equipments', slot)}:
                    if name:
                        gear_posts.setdefault(name, {}).setdefault(slot, set()).add(entry.guide_id)
    for name in sorted(gear_posts, key=lambda item: (-len(set().union(*gear_posts[item].values())), item[0])):
        both = set().union(*gear_posts[name].values())
        cells = [f'{len(gear_posts[name].get(slot, ()))} 帖；{counted(wearers.get(name, {}).get(slot, Counter()))}' for slot in SLOTS]
        out.append(f'| {name} | {len(both)} | ' + ' | '.join(cells) + ' |')
    out.append('')
    out.append('## 终局主角光环（分优选和次选）')
    out.append('')
    listed, listed_posts = slot_counts(picked, 'spot_lights')
    out.append('| 角色 | 有几帖给他列了主角光环 | 优选主角光环（几帖） | 次选主角光环（几帖） |')
    out.append('|---|---|---|---|')
    for who in sorted(listed_posts, key=lambda name: (-len(listed_posts[name]), name)):
        cells = [counted(listed.get(who, {}).get(slot, Counter())) for slot in SLOTS]
        out.append(f'| {who} | {len(listed_posts[who])} | ' + ' | '.join(cells) + ' |')
    out.append('')
    return '\n'.join(out) + '\n'


def common_items(counter: Counter[str], least: int = 3) -> str:
    """「名字 几帖」只列到 least 帖以上的,帖数多的在前;最后写明略掉了多少种不到的。"""
    kept = counted(Counter({name: count for name, count in counter.items() if count >= least}))
    dropped = sum(1 for count in counter.values() if count < least)
    return (kept or '没有') + (f'（另有 {dropped} 种不到 {least} 帖，略）' if dropped else '')


def use_count(record: dict) -> int:
    """页面上的使用数(game_data.recent_interact.use);没有或者不是数字,当 0。"""
    try:
        return int(((record.get('game_data') or {}).get('recent_interact') or {}).get('use') or 0)
    except (TypeError, ValueError):
        return 0


def bucket_key(record: dict, main: str) -> str:
    """给帖分档用的档名。这一篇有主羁绊时是「主羁绊几人」(追击5、追击7),因为主羁绊几人往往就是不同的打法;
    没有主羁绊的时候(清单的「哪一种打法」一栏不是羁绊名)按终局上场人数分(终局9人)。"""
    if main:
        count = next((number for name, number, _ in trait_members(record, 'Final') if name == main), 0)
        return f'{main}{count}' if count else f'没有{main}'
    return f'终局{len(record_roles(record_stage(record, "Final")))}人'


def main_trait(styles: Counter[str], records: list[dict]) -> str:
    """这一篇的主羁绊:清单里「哪一种打法」一栏写得最多的那个名字,并且它确实是帖子里出现过的羁绊名;不然给空串。"""
    known = {name for record in records for name, _, _ in trait_members(record, 'Final')}
    return next((name for name, _ in styles.most_common() if name in known), '')


def trait_members(record: dict, stage_name: str) -> list[tuple[str, int, list[str]]]:
    """一个阶段上着的羁绊,每个是(名字, 人数, 成员名字)。成员照羁绊条目里记着的成员编号,对回阶段名单里的角色。"""
    roles = record_roles(record_stage(record, stage_name))
    result: list[tuple[str, int, list[str]]] = []
    for trait in record_stage(record, stage_name).get('traits') or []:
        member_ids = {str(value) for value in trait.get('role_ids') or []}
        result.append((str(trait.get('trait_name') or ''), int(trait.get('current_role_count') or 0),
                       [canon(str(role.get('name') or '')) for role in roles
                        if str(role.get('id')) in member_ids or str(role.get('avatar_id')) in member_ids]))
    return result


def group_by_bucket(posts: list[tuple[str, dict]], main: str) -> list[tuple[str, list[tuple[str, dict]]]]:
    """按档给帖分组(档名见 bucket_key),帖多的档排前面;档里使用数多的帖排前面。

    不到 SMALL_BUCKET 帖的档并成一档「其它」。分档是给读的人看主流和变体用的起点,档里的帖是不是同一种打法,还要人再看。"""
    groups: dict[str, list[tuple[str, dict]]] = {}
    for guide_id, record in posts:
        groups.setdefault(bucket_key(record, main), []).append((guide_id, record))
    ordered = sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
    result = [(key, members) for key, members in ordered if len(members) >= SMALL_BUCKET]
    rest = [post for _, members in ordered if len(members) < SMALL_BUCKET for post in members]
    if rest:
        result.append((f'其它不到 {SMALL_BUCKET} 帖的档', rest))
    return [(key, sorted(members, key=lambda post: (-use_count(post[1]), post[0]))) for key, members in result]


def description_length(record: dict) -> int:
    """作者写的说明有几个字;没写当 0。"""
    return len(str(record.get('description') or '').strip())


def _quota(sizes: dict[str, int]) -> dict[str, int]:
    """各档的名额:按帖数占的比例分 CANDIDATE_MAX 个。整数部分先给,剩下的名额给小数部分最大的几档;每档不超过自己的帖数。"""
    total = sum(sizes.values())
    if total <= CANDIDATE_MAX:
        return dict(sizes)
    exact = {key: CANDIDATE_MAX * size / total for key, size in sizes.items()}
    quotas = {key: min(int(share), sizes[key]) for key, share in exact.items()}
    leftover = CANDIDATE_MAX - sum(quotas.values())
    for key in sorted(exact, key=lambda name: (-(exact[name] - int(exact[name])), name)):
        if leftover <= 0:
            break
        if quotas[key] < sizes[key]:
            quotas[key] += 1
            leftover -= 1
    return quotas


def candidate_order(posts: list[tuple[str, dict]], main: str) -> list[tuple[str, dict]]:
    """「读的顺序」里排哪些帖、谁先谁后:最多 CANDIDATE_MAX 帖,排不进去的不细读。

    先按档(档名见 bucket_key)分堆,各堆按帖数占的比例分名额。堆里作者说明字数多的排前面:说明越长,读得到的东西越多;
    只有名单没有说明的帖,名单和装备的数统计里已经有了。一样长按使用数。
    然后各堆按名额的比例交错排进同一个名单:读到前面任何一段停下,读到的各档比例都和整篇差不多,小档的打法不会被大档挤到读不到。
    """
    groups: dict[str, list[tuple[str, dict]]] = {}
    for guide_id, record in posts:
        groups.setdefault(bucket_key(record, main), []).append((guide_id, record))
    ranked = {key: sorted(members, key=lambda post: (-description_length(post[1]), -use_count(post[1]), post[0]))
              for key, members in groups.items()}
    quotas = _quota({key: len(members) for key, members in ranked.items()})
    chosen = {key: members[:quotas[key]] for key, members in ranked.items()}
    total = sum(len(members) for members in chosen.values())
    position: Counter[str] = Counter()
    result: list[tuple[str, dict]] = []
    while len(result) < total:
        ready = [key for key, members in chosen.items() if position[key] < len(members)]
        key = min(ready, key=lambda name: (position[name] / quotas[name], -quotas[name], name))
        result.append(chosen[key][position[key]])
        position[key] += 1
    return result


# 进度文件里记结果的那一行:「- [几点几分] 攻略 id 已细读 / 跳过 / 卡住」。时间和攻略 id 外面有没有方括号都认。
PROGRESS_LINE = re.compile(r'^-\s*\[[^\]]*\]\s*\[?(?P<guide_id>[0-9A-Za-z]{8})\]?\s*(?P<result>已细读|跳过|卡住)')


def parse_progress(path: pathlib.Path) -> dict[str, str]:
    """进度文件里每一帖最后记的结果:攻略 id 前 8 位 → 已细读 / 跳过 / 卡住。同一帖记了几行,以最后一行为准。文件不存在当没有。"""
    if not path.exists():
        return {}
    results: dict[str, str] = {}
    for line in path.read_text(encoding='utf-8').split('\n'):
        matched = PROGRESS_LINE.match(line.strip())
        if matched:
            results[matched.group('guide_id')] = matched.group('result')
    return results


def has_ending(text: str) -> bool:
    """细读文件的结尾第一章下面有没有字。结尾第一章汇编排只收写了这一章的帖。"""
    marker = '### 1. ' + ENDING_CHAPTERS[0]
    start = text.find(marker)
    if start < 0:
        return False
    rest = text[start:].split('\n', 1)[1] if '\n' in text[start:] else ''
    return bool(rest.split('### 2. ')[0].strip())


def build_endings(read_dir: pathlib.Path, list_path: pathlib.Path, guide: str) -> str:
    """一篇阵容攻略里已经细读完的各帖,各抽一份结尾第一章「这一帖要改正稿什么」,汇成一份。

    一篇以前有别人细读过几帖的时候,新派的子 agent 写正稿第一版以前读它:前面每一帖要改正稿什么、为什么,
    都在这一份里,不用一份份去翻原文件(实测五帖约 50KB)。只抽第一章;第二章是拿不准的,留在各份细读文件里,
    不收。只有骨架、还没写结尾的帖不收。"""
    out = [f'# 《{guide}》已经细读完的各帖：这一帖要改正稿什么', '',
           '> 脚本从各份细读文件里抽的。完整内容看各份细读文件。', '']
    first_chapter = '### 1. ' + ENDING_CHAPTERS[0]
    count = 0
    for guide_id, _, _ in read_list_rows(list_path, guide):
        path = read_dir / f'{guide_id}.md'
        if not path.exists():
            continue
        text = path.read_text(encoding='utf-8')
        start = text.find(first_chapter)
        if start < 0 or not has_ending(text):
            continue
        stop = text.find('### 2. ', start)
        count += 1
        out.append(f'## {guide_id}　{text.split(chr(10), 1)[0].lstrip("# ").strip()}')
        out.append('')
        out.append(text[start:stop if stop > start else len(text)].strip())
        out.append('')
    if count == 0:
        out.append('这一篇还没有细读完的帖。')
    return '\n'.join(out) + '\n'


def is_guide_id(text: str) -> bool:
    """是不是攻略 id 的前 8 位(8 个小写的 16 进制字符)。统计、清单这些文件的下划线开头的名字不算。"""
    return len(text) == 8 and all(char in '0123456789abcdef' for char in text)


def refresh_document(path: pathlib.Path, entry: DigestEntry, entries: list[DigestEntry], posts: list[RawPost], season: str) -> str:
    """已有的细读文件只换开头的材料(「## 正文」以前的部分),正文和结尾原样留着。

    头部「属于哪篇阵容攻略」那一行是人填过的,照旧文件里的抄回来。细读的人在材料块里自己加的字会跟着丢。"""
    old = path.read_text(encoding='utf-8')
    cut = old.find(BODY_MARK + '\n')
    if cut < 0:
        return '文件里找不到「## 正文」这一行，没改。'
    belong = EMPTY_BELONG
    for line in old[:cut].split('\n'):
        if line.startswith(GUIDE_LINE_PREFIX):
            belong = line[len(GUIDE_LINE_PREFIX):]
            break
    fresh = build_document(entry, entries, posts, season, belong)
    new_cut = fresh.find(BODY_MARK + '\n')
    path.write_text(fresh[:new_cut] + old[cut:], encoding='utf-8', newline=LF)
    return '开头的材料换成最新的了，正文和结尾没动。'


def refresh_files(ids: list[str], out_dir: pathlib.Path, season: str) -> int:
    """给一批已有的细读文件换开头的材料:只处理目录里已有的文件、原始记录里找得到的帖。不动清单。"""
    index = load_digest_index()
    posts_by_id = group_posts(set(ids))
    done = 0
    code = 0
    for guide_id in ids:
        entries = index.get(guide_id, [])
        path = out_dir / f'{guide_id}.md'
        if not entries:
            print(f'{guide_id}：逐帖摘要里没有这一帖，没改。')
            code = 1
            continue
        if not path.exists():
            continue
        posts = posts_by_id.get(guide_id, [])
        if not posts:
            print(f'{guide_id}：原始记录里没找到这一帖，没改。')
            continue
        print(f'{guide_id}：{refresh_document(path, entries[0], entries, posts, season)}')
        done += 1
    print(f'换了 {done} 份，目录 {out_dir}')
    return code


def check_all(report: pathlib.Path) -> int:
    """全部逐帖摘要对一遍原始记录:找得到吗、名单对不对得上、摘要里的「前/后」和记录里的栏位什么关系。"""
    index = load_digest_index()
    found: dict[str, list[str]] = {}
    label_counter: Counter[tuple[str, str, str]] = Counter()
    roster_mismatch: list[str] = []
    stat_mismatch: list[str] = []
    for post in iter_raw_posts(set(index)):
        guide_id = str(post.record.get('id', ''))[:8]
        found.setdefault(guide_id, []).append(post.where())
        for entry in index.get(guide_id, []):
            where = f'{guide_id} 第 {entry.batch} 批第 {entry.index} 帖'
            raw_stages = {str(stage.get('stage', '')): stage for stage in post.stages}
            for stage_name in STAGES:
                tokens = digest_tokens(entry.rosters.get(stage_name, ''))
                if not tokens:
                    continue
                roles = stage_roles(raw_stages.get(stage_name, {}))
                raw_by_name = {plain(role.name): role for role in roles}
                digest_names = sorted(plain(token_parts(token)[0]) for token in tokens)
                raw_names = sorted(plain(role.name) for role in roles)
                if digest_names != raw_names:
                    roster_mismatch.append(
                        f'{where} {stage_name}：只在摘要里 {sorted(set(digest_names) - set(raw_names))}，'
                        f'只在记录里 {sorted(set(raw_names) - set(digest_names))}')
                for token in tokens:
                    name, cost, star, label = token_parts(token)
                    role = raw_by_name.get(plain(name))
                    if role is None:
                        continue
                    label_counter[(role.stand, label, role.row)] += 1
                    if cost != str(role.cost) or star != str(role.star):
                        stat_mismatch.append(f'{where} {stage_name} {name}：摘要 r{cost}★{star}，记录 费{role.cost} {role.star}星')

    out: list[str] = []
    total = sum(len(entries) for entries in index.values())
    out.append(f'逐帖摘要一共 {total} 帖，攻略 id {len(index)} 个。')
    batches = Counter(entry.batch for entries in index.values() for entry in entries)
    out.append('各批帖数：' + '，'.join(f'R{batch} {count}' for batch, count in sorted(batches.items())))
    repeated = {guide_id: entries for guide_id, entries in index.items() if len(entries) > 1}
    out.append(f'同一帖在逐帖摘要里出现两次以上的：{len(repeated)} 个。')
    for guide_id, entries in repeated.items():
        out.append(f'  {guide_id}：' + '，'.join(f'第 {entry.batch} 批第 {entry.index} 帖' for entry in entries))
    missing = sorted(guide_id for guide_id in index if guide_id not in found)
    out.append(f'原始记录里找不到的：{len(missing)} 个。')
    out.append('  ' + ' '.join(missing) if missing else '  无')
    twice = {guide_id: places for guide_id, places in found.items() if len(places) > 1}
    out.append(f'榜单记录有一条以上的：{len(twice)} 个。')
    for guide_id, places in twice.items():
        out.append(f'  {guide_id}：' + '；'.join(places))
    out.append('摘要里括号里的「前/后」和原始记录的关系（能站哪一边，摘要里写的，记录里排在）：出现次数')
    for key, count in sorted(label_counter.items()):
        out.append(f'  {key}：{count}')
    out.append(f'名单对不上的：{len(roster_mismatch)} 处。')
    out.extend('  ' + line for line in roster_mismatch)
    out.append(f'费用、星级对不上的：{len(stat_mismatch)} 处。')
    out.extend('  ' + line for line in stat_mismatch)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text('\n'.join(out) + '\n', encoding='utf-8', newline=LF)
    return 0


def main(argv: list[str] | None = None) -> int:
    # 输出重定向到文件时 Windows 默认按 GBK 写,角色名里的「•」写不出去;统一成 UTF-8。
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='给一帖攻略生成细读文件')
    parser.add_argument('ids', nargs='*', help='攻略 id（逐帖摘要标题行括号里的 8 位）')
    parser.add_argument('--guide', help='算进哪篇阵容攻略')
    parser.add_argument('--style', default='', help='这篇攻略里的哪一种打法')
    parser.add_argument('--why', default='', help='为什么算进这一篇，写进清单那一行；不给就写「待填」')
    parser.add_argument('--stats', action='store_true', help='不给攻略 id；按清单给 --guide 那一篇算一份统计')
    parser.add_argument('--progress', type=pathlib.Path,
                        help='配 --stats：只算这个进度文件里记了「已细读」的帖，另存成 _统计-<攻略名>-细读.md；不给就按清单全部算')
    parser.add_argument('--endings', action='store_true', help='不给攻略 id；把 --guide 那一篇已经细读完的各帖的结尾第一章汇成一份')
    parser.add_argument('--season', default=DEFAULT_SEASON, help='赛季文件夹名')
    parser.add_argument('--out', type=pathlib.Path, help='细读文件写到哪个目录；不给就是追踪目录里这个赛季的「攻略细读」')
    parser.add_argument('--force', action='store_true', help='已经有了也重新生成（写过的正文会丢）')
    parser.add_argument('--refresh', action='store_true',
                        help='已有的细读文件只把开头的材料换成最新的，正文和结尾两章原样不动；不给攻略 id 就是目录里全部细读文件')
    parser.add_argument('--replace-belong', action='store_true',
                        help='换归属：清单里这个攻略 id 记在别的篇名下的行删掉。只管清单；细读文件头部的归属，'
                             '没写过的配 --force 重生成，写过的要手改')
    parser.add_argument('--check-all', action='store_true', help='不生成文件，把全部逐帖摘要和原始记录对一遍')
    parser.add_argument('--report', type=pathlib.Path, help='--check-all 的报告写到哪个文件')
    args = parser.parse_args(argv)
    if args.check_all:
        if args.report is None:
            parser.error('--check-all 要配 --report')
        return check_all(args.report)
    if args.progress is not None and not args.stats:
        parser.error('--progress 要配 --stats')
    if args.stats:
        if not args.guide:
            parser.error('--stats 要配 --guide')
        out_dir = args.out if args.out is not None else TRACKING_DIR / args.season / READ_DIR_NAME
        suffix = STATS_READ_SUFFIX if args.progress is not None else ''
        target = out_dir / f'{STATS_PREFIX}{args.guide}{suffix}.md'
        out_dir.mkdir(parents=True, exist_ok=True)
        target.write_text(build_stats(out_dir / LIST_NAME, args.guide, args.progress), encoding='utf-8', newline=LF)
        print(f'统计写进了 {target}')
        return 0
    if args.endings:
        if not args.guide:
            parser.error('--endings 要配 --guide')
        out_dir = args.out if args.out is not None else TRACKING_DIR / args.season / READ_DIR_NAME
        target = out_dir / f'{ENDINGS_PREFIX}{args.guide}.md'
        out_dir.mkdir(parents=True, exist_ok=True)
        target.write_text(build_endings(out_dir, out_dir / LIST_NAME, args.guide), encoding='utf-8', newline=LF)
        print(f'结尾第一章汇编写进了 {target}')
        return 0
    if args.refresh:
        if args.guide:
            parser.error('--refresh 不改清单和归属，不要配 --guide')
        out_dir = args.out if args.out is not None else TRACKING_DIR / args.season / READ_DIR_NAME
        ids = args.ids or sorted(path.stem for path in out_dir.glob('*.md') if is_guide_id(path.stem))
        return refresh_files(ids, out_dir, args.season)
    if not args.ids:
        parser.error('要给至少一个攻略 id，或者用 --check-all')

    belong = f'《{args.guide}》' + (f'的「{args.style}」打法' if args.style else '') if args.guide else EMPTY_BELONG
    index = load_digest_index()
    out_dir = args.out if args.out is not None else TRACKING_DIR / args.season / READ_DIR_NAME
    ids = [raw_id.strip().lower()[:8] for raw_id in args.ids]
    posts_by_id = group_posts(set(ids))
    code = 0
    for guide_id in ids:
        entries = index.get(guide_id, [])
        if not entries:
            print(f'{guide_id}：逐帖摘要里没有这一帖。')
            code = 1
            continue
        entry = entries[0]
        path = out_dir / f'{guide_id}.md'
        if path.exists() and not args.force:
            if args.guide:
                print(f'{guide_id}：{add_belong_line(path, belong, args.replace_belong)}')
                print(upsert_list_row(out_dir / LIST_NAME, entry, args.guide, args.style, args.why, args.replace_belong))
            else:
                print(f'{guide_id}：已经有了，没覆盖。只想写上属于哪篇阵容攻略，带 --guide 运行。')
            continue
        posts = posts_by_id.get(guide_id, [])
        out_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(build_document(entry, entries, posts, args.season, belong), encoding='utf-8', newline=LF)
        print(f'{guide_id}：已写 {path.name}；榜单记录 {len(posts)} 条，原始记录{"找到了" if posts else "没找到"}。')
        if args.guide:
            print(upsert_list_row(out_dir / LIST_NAME, entry, args.guide, args.style, args.why, args.replace_belong))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
