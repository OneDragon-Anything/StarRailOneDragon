
# 归包判据(用户语义):本包 = 画面 op(对某画面的观察-决策-
# 执行-收工全程处理,文件名 cw_screen_<画面/业务>);其内部消费的动作 op
# (单动作/动作序列)归 cw_op 包。
# 例外:cw_use_chimera_item_on_banner.py(拖道具到奇兽花园横幅)、
# cw_unlock_train_shop.py(点开拓商店面板中央展示卡解锁)是只给 agent 用
# 的 op——bot 没有对应动作、对局状态里没有账,不写回执,
# 所以不进 cw_op 的动作 op 体系,放在它操作的备战画面 op 这一包。
