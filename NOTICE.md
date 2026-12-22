# NOTICE

本仓库是 Jonnyhlkw/muse-xkit v3.0.1 的 fork，遵循 MIT 协议（见 LICENSE，原作者版权声明保留）。

本地补丁（2026-12-19）：scripts/xkit.py 中 syndication 回退通道，思路借鉴
nyanshiba/muse-tan 的 x_thread（MIT），代码为独立实现。

本地补丁（2026-12-22）：Keenable 搜索腿默认开（免 Key 公共端点，
XKIT_KEENABLE=0 可关）；read 回退链加 vxTwitter（api.vxtwitter.com，
只发帖子 id）与 X oEmbed（publish.x.com，只发帖子 URL）两腿，
思路借鉴单帖阅读技能的回退梯，代码为独立实现，
XKIT_VXTWITTER=0 / XKIT_OEMBED=0 可关。

上游：https://github.com/Jonnyhlkw/muse-xkit
借鉴：https://github.com/nyanshiba/muse-tan
