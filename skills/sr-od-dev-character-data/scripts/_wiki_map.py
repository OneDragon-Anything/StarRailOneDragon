"""官方 wiki 角色映射(内嵌替代原 characters-full.json,2026-11-12 废除中间 JSON)。

数据 = 米游社百科角色频道快照:数字 avatarId → 中文名/英文名/命途/属性/星级/
国际服互连 id(hoyowiki_page_id)。source=unmapped 条目为占位
(未连上 wiki 的 avatarId)。消费方 = 同目录的 align_character_ids;非项目运行时依赖
(运行时的角色编号与官方词条编号登记在 assets/game_data/character/characters.json)。

刷新:新角色手工加条目(或重跑外部合并管线后回填),跑 align_character_ids.py 对账验证。
"""

WIKI_CHARACTERS: dict = {
 "999": {
  "cn": None,
  "source": "unmapped"
 },
 "1001": {
  "cn": "三月七",
  "path": "Preservation",
  "element": "ice",
  "rarity": 4,
  "source": "miyoushe-official"
 },
 "1002": {
  "cn": "丹恒",
  "path": "TheHunt",
  "element": "wind",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Dan Heng",
  "en_normalized": "danheng",
  "hoyowiki_page_id": "8"
 },
 "1003": {
  "cn": "姬子",
  "path": "Erudition",
  "element": "fire",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Himeko",
  "en_normalized": "himeko",
  "hoyowiki_page_id": "9"
 },
 "1004": {
  "cn": "瓦尔特",
  "path": "Nihility",
  "element": "imaginary",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Welt",
  "en_normalized": "welt",
  "hoyowiki_page_id": "10"
 },
 "1005": {
  "cn": "卡芙卡",
  "path": "Nihility",
  "element": "lightning",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Kafka ",
  "en_normalized": "kafka",
  "hoyowiki_page_id": "791"
 },
 "1006": {
  "cn": "银狼",
  "path": "Nihility",
  "element": "quantum",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Silver Wolf",
  "en_normalized": "silverwolf",
  "hoyowiki_page_id": "710"
 },
 "1008": {
  "cn": "阿兰",
  "path": "Destruction",
  "element": "lightning",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Arlan",
  "en_normalized": "arlan",
  "hoyowiki_page_id": "11"
 },
 "1009": {
  "cn": "艾丝妲",
  "path": "Harmony",
  "element": "fire",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Asta",
  "en_normalized": "asta",
  "hoyowiki_page_id": "12"
 },
 "1013": {
  "cn": "黑塔",
  "path": "Erudition",
  "element": "ice",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Herta",
  "en_normalized": "herta",
  "hoyowiki_page_id": "13"
 },
 "1014": {
  "cn": "Saber",
  "path": "Destruction",
  "element": "wind",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Saber",
  "en_normalized": "saber",
  "hoyowiki_page_id": "3767"
 },
 "1015": {
  "cn": "Archer",
  "path": "TheHunt",
  "element": "quantum",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Archer",
  "en_normalized": "archer",
  "hoyowiki_page_id": "3768"
 },
 "1101": {
  "cn": "布洛妮娅",
  "path": "Harmony",
  "element": "wind",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Bronya",
  "en_normalized": "bronya",
  "hoyowiki_page_id": "14"
 },
 "1102": {
  "cn": "希儿",
  "path": "TheHunt",
  "element": "quantum",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Seele",
  "en_normalized": "seele",
  "hoyowiki_page_id": "15"
 },
 "1103": {
  "cn": "希露瓦",
  "path": "Erudition",
  "element": "lightning",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Serval",
  "en_normalized": "serval",
  "hoyowiki_page_id": "16"
 },
 "1104": {
  "cn": "杰帕德",
  "path": "Preservation",
  "element": "ice",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Gepard",
  "en_normalized": "gepard",
  "hoyowiki_page_id": "17"
 },
 "1105": {
  "cn": "娜塔莎",
  "path": "Abundance",
  "element": "physical",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Natasha",
  "en_normalized": "natasha",
  "hoyowiki_page_id": "18"
 },
 "1106": {
  "cn": "佩拉",
  "path": "Nihility",
  "element": "ice",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Pela",
  "en_normalized": "pela",
  "hoyowiki_page_id": "19"
 },
 "1107": {
  "cn": "克拉拉",
  "path": "Destruction",
  "element": "physical",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Clara",
  "en_normalized": "clara",
  "hoyowiki_page_id": "20"
 },
 "1108": {
  "cn": "桑博",
  "path": "Nihility",
  "element": "wind",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Sampo",
  "en_normalized": "sampo",
  "hoyowiki_page_id": "21"
 },
 "1109": {
  "cn": "虎克",
  "path": "Destruction",
  "element": "fire",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Hook",
  "en_normalized": "hook",
  "hoyowiki_page_id": "22"
 },
 "1110": {
  "cn": "玲可",
  "path": "Abundance",
  "element": "quantum",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Lynx",
  "en_normalized": "lynx",
  "hoyowiki_page_id": "1228"
 },
 "1111": {
  "cn": "卢卡",
  "path": "Nihility",
  "element": "physical",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Luka",
  "en_normalized": "luka",
  "hoyowiki_page_id": "801"
 },
 "1112": {
  "cn": "托帕&账账",
  "path": "TheHunt",
  "element": "fire",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Topaz & Numby ",
  "en_normalized": "topaznumby",
  "hoyowiki_page_id": "1389"
 },
 "1201": {
  "cn": "青雀",
  "path": "Erudition",
  "element": "quantum",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Qingque",
  "en_normalized": "qingque",
  "hoyowiki_page_id": "24"
 },
 "1202": {
  "cn": "停云",
  "path": "Harmony",
  "element": "lightning",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Tingyun",
  "en_normalized": "tingyun",
  "hoyowiki_page_id": "25"
 },
 "1203": {
  "cn": "罗刹",
  "path": "Abundance",
  "element": "imaginary",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Luocha",
  "en_normalized": "luocha",
  "hoyowiki_page_id": "711"
 },
 "1204": {
  "cn": "景元",
  "path": "Erudition",
  "element": "lightning",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Jing Yuan",
  "en_normalized": "jingyuan",
  "hoyowiki_page_id": "26"
 },
 "1205": {
  "cn": "刃",
  "path": "Destruction",
  "element": "wind",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Blade",
  "en_normalized": "blade",
  "hoyowiki_page_id": "789"
 },
 "1206": {
  "cn": "素裳",
  "path": "TheHunt",
  "element": "physical",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Sushang",
  "en_normalized": "sushang",
  "hoyowiki_page_id": "27"
 },
 "1207": {
  "cn": "驭空",
  "path": "Harmony",
  "element": "imaginary",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Yukong",
  "en_normalized": "yukong",
  "hoyowiki_page_id": "712"
 },
 "1208": {
  "cn": "符玄",
  "path": "Preservation",
  "element": "quantum",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Fu Xuan",
  "en_normalized": "fuxuan",
  "hoyowiki_page_id": "804"
 },
 "1209": {
  "cn": "彦卿",
  "path": "TheHunt",
  "element": "ice",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Yanqing",
  "en_normalized": "yanqing",
  "hoyowiki_page_id": "28"
 },
 "1210": {
  "cn": "桂乃芬",
  "path": "Nihility",
  "element": "fire",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Guinaifen ",
  "en_normalized": "guinaifen",
  "hoyowiki_page_id": "1392"
 },
 "1211": {
  "cn": "白露",
  "path": "Abundance",
  "element": "lightning",
  "rarity": 5,
  "source": "miyoushe-official",
  "feature_char": "bailu",
  "en": "Bailu",
  "en_normalized": "bailu",
  "hoyowiki_page_id": "29"
 },
 "1212": {
  "cn": "镜流",
  "path": "Destruction",
  "element": "ice",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Jingliu ",
  "en_normalized": "jingliu",
  "hoyowiki_page_id": "1387"
 },
 "1213": {
  "cn": "丹恒•饮月",
  "path": "Destruction",
  "element": "imaginary",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Dan Heng • Imbibitor Lunae ",
  "en_normalized": "danhengimbibitorlunae",
  "hoyowiki_page_id": "1226"
 },
 "1214": {
  "cn": "雪衣",
  "path": "Destruction",
  "element": "quantum",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Xueyi",
  "en_normalized": "xueyi",
  "hoyowiki_page_id": "1640"
 },
 "1215": {
  "cn": "寒鸦",
  "path": "Harmony",
  "element": "physical",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Hanya",
  "en_normalized": "hanya",
  "hoyowiki_page_id": "1537"
 },
 "1217": {
  "cn": "藿藿",
  "path": "Abundance",
  "element": "wind",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Huohuo ",
  "en_normalized": "huohuo",
  "hoyowiki_page_id": "1533"
 },
 "1218": {
  "cn": "椒丘",
  "path": None,
  "element": None,
  "rarity": None,
  "feature_char": "jiaoqiu",
  "source": "miyoushe-official",
  "en": "Jiaoqiu",
  "en_normalized": "jiaoqiu",
  "hoyowiki_page_id": "2643"
 },
 "1220": {
  "cn": "飞霄",
  "path": "TheHunt",
  "element": "wind",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Feixiao",
  "en_normalized": "feixiao",
  "hoyowiki_page_id": "2947"
 },
 "1221": {
  "cn": "云璃",
  "path": "Destruction",
  "element": "physical",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Yunli",
  "en_normalized": "yunli",
  "hoyowiki_page_id": "2642"
 },
 "1222": {
  "cn": "灵砂",
  "path": "Abundance",
  "element": "fire",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Lingsha",
  "en_normalized": "lingsha",
  "hoyowiki_page_id": "2948"
 },
 "1223": {
  "cn": "貊泽",
  "path": "TheHunt",
  "element": "lightning",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Moze",
  "en_normalized": "moze",
  "hoyowiki_page_id": "2949"
 },
 "1224": {
  "cn": "仙舟三月七",
  "path": "TheHunt",
  "element": "imaginary",
  "rarity": 4,
  "source": "miyoushe-official"
 },
 "1225": {
  "cn": "忘归人",
  "path": "Nihility",
  "element": "fire",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Fugue",
  "en_normalized": "fugue",
  "hoyowiki_page_id": "3151"
 },
 "1301": {
  "cn": "加拉赫",
  "path": "Abundance",
  "element": "fire",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Gallagher",
  "en_normalized": "gallagher",
  "hoyowiki_page_id": "1924"
 },
 "1302": {
  "cn": "银枝",
  "path": "Erudition",
  "element": "physical",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Argenti",
  "en_normalized": "argenti",
  "hoyowiki_page_id": "1535"
 },
 "1303": {
  "cn": "阮•梅",
  "path": "Harmony",
  "element": "ice",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Ruan Mei",
  "en_normalized": "ruanmei",
  "hoyowiki_page_id": "1638"
 },
 "1304": {
  "cn": "砂金",
  "path": "Preservation",
  "element": "imaginary",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Aventurine",
  "en_normalized": "aventurine",
  "hoyowiki_page_id": "1920"
 },
 "1305": {
  "cn": "真理医生",
  "path": "TheHunt",
  "element": "imaginary",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Dr. Ratio",
  "en_normalized": "drratio",
  "hoyowiki_page_id": "1639"
 },
 "1306": {
  "cn": "花火",
  "path": "Harmony",
  "element": "quantum",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Sparkle",
  "en_normalized": "sparkle",
  "hoyowiki_page_id": "1807"
 },
 "1307": {
  "cn": "黑天鹅",
  "path": "Nihility",
  "element": "wind",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Black Swan",
  "en_normalized": "blackswan",
  "hoyowiki_page_id": "1806"
 },
 "1308": {
  "cn": "黄泉",
  "path": "Nihility",
  "element": "lightning",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Acheron",
  "en_normalized": "acheron",
  "hoyowiki_page_id": "1919"
 },
 "1309": {
  "cn": "知更鸟",
  "path": "Harmony",
  "element": "physical",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Robin",
  "en_normalized": "robin",
  "hoyowiki_page_id": "2366"
 },
 "1310": {
  "cn": "流萤",
  "path": "Destruction",
  "element": "fire",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Firefly ",
  "en_normalized": "firefly",
  "hoyowiki_page_id": "2494"
 },
 "1312": {
  "cn": "米沙",
  "path": "Destruction",
  "element": "ice",
  "rarity": 4,
  "source": "miyoushe-official",
  "en": "Misha",
  "en_normalized": "misha",
  "hoyowiki_page_id": "1808"
 },
 "1313": {
  "cn": "星期日",
  "path": "Harmony",
  "element": "imaginary",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Sunday",
  "en_normalized": "sunday",
  "hoyowiki_page_id": "3150"
 },
 "1314": {
  "cn": "翡翠",
  "path": "Erudition",
  "element": "quantum",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Jade",
  "en_normalized": "jade",
  "hoyowiki_page_id": "2495"
 },
 "1315": {
  "cn": "波提欧",
  "path": "TheHunt",
  "element": "physical",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Boothill",
  "en_normalized": "boothill",
  "hoyowiki_page_id": "2367"
 },
 "1317": {
  "cn": "乱破",
  "path": "Erudition",
  "element": "imaginary",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Rappa",
  "en_normalized": "rappa",
  "hoyowiki_page_id": "3057"
 },
 "1321": {
  "cn": "大丽花",
  "path": "Nihility",
  "element": "fire",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "The Dahlia",
  "en_normalized": "thedahlia",
  "hoyowiki_page_id": "4060"
 },
 "1401": {
  "cn": "大黑塔",
  "path": "Erudition",
  "element": "ice",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "The Herta ",
  "en_normalized": "theherta",
  "hoyowiki_page_id": "3285"
 },
 "1402": {
  "cn": "阿格莱雅",
  "path": "Memory",
  "element": "lightning",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Aglaea",
  "en_normalized": "aglaea",
  "hoyowiki_page_id": "3286"
 },
 "1403": {
  "cn": "缇宝",
  "path": "Harmony",
  "element": "quantum",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Tribbie ",
  "en_normalized": "tribbie",
  "hoyowiki_page_id": "3322"
 },
 "1404": {
  "cn": "万敌",
  "path": "Destruction",
  "element": "imaginary",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Mydei",
  "en_normalized": "mydei",
  "hoyowiki_page_id": "3324"
 },
 "1405": {
  "cn": "那刻夏",
  "path": "Erudition",
  "element": "wind",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Anaxa",
  "en_normalized": "anaxa",
  "hoyowiki_page_id": "3561"
 },
 "1406": {
  "cn": "赛飞儿",
  "path": "Nihility",
  "element": "quantum",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Cipher",
  "en_normalized": "cipher",
  "hoyowiki_page_id": "3691"
 },
 "1407": {
  "cn": "遐蝶",
  "path": "Memory",
  "element": "quantum",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Castorice",
  "en_normalized": "castorice",
  "hoyowiki_page_id": "3560"
 },
 "1408": {
  "cn": "白厄",
  "path": "Destruction",
  "element": "physical",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Phainon",
  "en_normalized": "phainon",
  "hoyowiki_page_id": "3769"
 },
 "1409": {
  "cn": "风堇",
  "path": "Memory",
  "element": "wind",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Hyacine",
  "en_normalized": "hyacine",
  "hoyowiki_page_id": "3688"
 },
 "1410": {
  "cn": "海瑟音",
  "path": "Nihility",
  "element": "physical",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Hysilens",
  "en_normalized": "hysilens",
  "hoyowiki_page_id": "3885"
 },
 "1412": {
  "cn": "刻律德菈",
  "path": "Harmony",
  "element": "wind",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Cerydra",
  "en_normalized": "cerydra",
  "hoyowiki_page_id": "3886"
 },
 "1413": {
  "cn": "长夜月",
  "path": "Memory",
  "element": "ice",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Evernight",
  "en_normalized": "evernight",
  "hoyowiki_page_id": "3956"
 },
 "1414": {
  "cn": "丹恒•腾荒",
  "path": "Preservation",
  "element": "physical",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Dan Heng • Permansor Terrae",
  "en_normalized": "danhengpermansorterrae",
  "hoyowiki_page_id": "3957"
 },
 "1415": {
  "cn": "昔涟",
  "path": "Memory",
  "element": "ice",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Cyrene",
  "en_normalized": "cyrene",
  "hoyowiki_page_id": "4003"
 },
 "1501": {
  "cn": "火花",
  "path": "Elation",
  "element": "fire",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Sparxie",
  "en_normalized": "sparxie",
  "hoyowiki_page_id": "4737"
 },
 "1502": {
  "cn": "爻光",
  "path": "Elation",
  "element": "physical",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Yao Guang",
  "en_normalized": "yaoguang",
  "hoyowiki_page_id": "4736"
 },
 "1503": {
  "cn": "真珠",
  "path": "Elation",
  "element": "ice",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Pearl",
  "en_normalized": "pearl",
  "hoyowiki_page_id": "10192"
 },
 "1504": {
  "cn": "不死途",
  "path": "TheHunt",
  "element": "lightning",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Ashveil",
  "en_normalized": "ashveil",
  "hoyowiki_page_id": "4781"
 },
 "1505": {
  "cn": "绯英",
  "path": "Elation",
  "element": "physical",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Evanescia",
  "en_normalized": "evanescia",
  "hoyowiki_page_id": "5005"
 },
 "1506": {
  "cn": "银狼LV.999",
  "path": "Elation",
  "element": "imaginary",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Silver Wolf LV.999",
  "en_normalized": "silverwolflv999",
  "hoyowiki_page_id": "4997"
 },
 "1507": {
  "cn": "千冶•刃",
  "path": "Nihility",
  "element": "fire",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Mortenax Blade",
  "en_normalized": "mortenaxblade",
  "hoyowiki_page_id": "5217"
 },
 "1508": {
  "cn": "远坂凛",
  "path": "Erudition",
  "element": "quantum",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Rin Tohsaka",
  "en_normalized": "rintohsaka",
  "hoyowiki_page_id": "5339"
 },
 "1509": {
  "cn": "吉尔伽美什",
  "path": "Destruction",
  "element": "lightning",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Gilgamesh",
  "en_normalized": "gilgamesh",
  "hoyowiki_page_id": "5338"
 },
 "1510": {
  "cn": "姬子•启行",
  "path": "Erudition",
  "element": "fire",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Himeko • Nova",
  "en_normalized": "himekonova",
  "hoyowiki_page_id": "5335"
 },
 "1511": {
  "cn": "星神★阿哈",
  "path": "Elation",
  "element": "quantum",
  "rarity": 5,
  "source": "miyoushe-official"
 },
 "1512": {
  "cn": "知更鸟•晴歌",
  "path": "Memory",
  "element": "wind",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Robin • Summeretto",
  "en_normalized": "robinsummeretto",
  "hoyowiki_page_id": "6565"
 },
 "1513": {
  "cn": "砂金•戏浪",
  "path": "Elation",
  "element": "quantum",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Aventurine • Waveflair",
  "en_normalized": "aventurinewaveflair",
  "hoyowiki_page_id": "6566"
 },
 "8001": {
  "cn": "开拓者·毁灭",
  "path": "Destruction",
  "element": "physical",
  "rarity": 5,
  "source": "miyoushe-official"
 },
 "8002": {
  "cn": "开拓者·毁灭",
  "path": "Destruction",
  "element": "physical",
  "rarity": 5,
  "source": "miyoushe-official"
 },
 "8003": {
  "cn": "开拓者•存护",
  "path": "Preservation",
  "element": "fire",
  "rarity": 5,
  "source": "miyoushe-official"
 },
 "8004": {
  "cn": "开拓者•存护",
  "path": "Preservation",
  "element": "fire",
  "rarity": 5,
  "source": "miyoushe-official"
 },
 "8005": {
  "cn": "开拓者•同谐",
  "path": "Harmony",
  "element": "imaginary",
  "rarity": 5,
  "source": "miyoushe-official"
 },
 "8006": {
  "cn": "开拓者•同谐",
  "path": "Harmony",
  "element": "imaginary",
  "rarity": 5,
  "source": "miyoushe-official"
 },
 "8007": {
  "cn": "开拓者•记忆",
  "path": "Memory",
  "element": "ice",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Trailblazer - Remembrance",
  "en_normalized": "trailblazerremembrance",
  "hoyowiki_page_id": "3287"
 },
 "8008": {
  "cn": "开拓者•记忆",
  "path": "Memory",
  "element": "ice",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Trailblazer - Remembrance",
  "en_normalized": "trailblazerremembrance",
  "hoyowiki_page_id": "3287"
 },
 "8009": {
  "cn": "开拓者•欢愉",
  "path": "Elation",
  "element": "lightning",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Trailblazer: Elation",
  "en_normalized": "trailblazerelation",
  "hoyowiki_page_id": "5006"
 },
 "8010": {
  "cn": "开拓者•欢愉",
  "path": "Elation",
  "element": "lightning",
  "rarity": 5,
  "source": "miyoushe-official",
  "en": "Trailblazer: Elation",
  "en_normalized": "trailblazerelation",
  "hoyowiki_page_id": "5006"
 }
}
