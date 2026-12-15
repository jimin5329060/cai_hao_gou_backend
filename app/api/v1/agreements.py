"""
协议网页接口（API 路由）
========================

提供：
    GET /api/v1/agreements/user      用户服务协议（HTML 页面）
    GET /api/v1/agreements/privacy   隐私政策（HTML 页面）

说明：
    - 返回移动端适配的 HTML 页面，供 App「我的」页面通过 WebView 直接加载展示；
    - 页面内容由后端统一维护，修改协议文字不需要重新发版 App；
    - 协议公开可读，不挂鉴权依赖，未登录也能访问。
"""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

# 协议路由统一前缀 /agreements
router = APIRouter(prefix="/agreements", tags=["协议"])

# 协议生效/更新日期，显示在页面标题下方
_EFFECTIVE_DATE = "2026年12月15日"


def _render_agreement_html(
    title: str,
    effective_date: str,
    sections: list[tuple[str, str]],
) -> str:
    """
    把协议标题、生效日期与章节列表渲染成完整的移动端 HTML 页面。

    Args:
        title: 页面标题，如「用户服务协议」
        effective_date: 生效/更新日期文本
        sections: 章节列表，每一项为 (章节标题, 章节正文 HTML 片段)

    Returns:
        str: 带内联样式的完整 HTML 文档字符串
    """
    # 逐章节拼接小标题与正文，正文由本文件内的静态常量提供，不含外部输入
    sections_html = "".join(
        f"<section class=\"section\"><h2>{heading}</h2>{body}</section>"
        for heading, body in sections
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
  <title>{title}</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 20px 16px 40px;
      background: #F6F7F9;
      color: #1D2129;
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", "Microsoft YaHei", sans-serif;
      font-size: 14px;
      line-height: 1.8;
    }}
    .card {{
      max-width: 720px;
      margin: 0 auto;
      background: #FFFFFF;
      border-radius: 16px;
      padding: 20px 18px 8px;
    }}
    h1 {{
      margin: 0 0 6px;
      font-size: 20px;
      font-weight: 700;
      color: #1D2129;
    }}
    .meta {{
      margin: 0 0 18px;
      font-size: 12px;
      color: #86909C;
    }}
    .section {{ margin-bottom: 18px; }}
    h2 {{
      margin: 0 0 8px;
      padding-left: 10px;
      border-left: 3px solid #00B578;
      font-size: 15px;
      font-weight: 600;
      color: #1D2129;
      line-height: 1.4;
    }}
    p {{ margin: 0 0 8px; color: #4E5969; }}
    ul {{ margin: 0 0 8px; padding-left: 20px; color: #4E5969; }}
    li {{ margin-bottom: 4px; }}
    .footer {{
      margin-top: 24px;
      padding-top: 12px;
      border-top: 1px solid #F2F3F5;
      text-align: center;
      font-size: 12px;
      color: #86909C;
    }}
  </style>
</head>
<body>
  <div class="card">
    <h1>{title}</h1>
    <p class="meta">更新日期：{effective_date}　生效日期：{effective_date}</p>
    {sections_html}
    <p class="footer">菜好购 · 感谢您的信任与使用</p>
  </div>
</body>
</html>"""


# ---------------------------------------------------------------------------
# 用户服务协议内容
# ---------------------------------------------------------------------------
_USER_AGREEMENT_SECTIONS: list[tuple[str, str]] = [
    (
        "一、协议的范围",
        "<p>本协议是您与「菜好购」之间关于注册、登录和使用菜好购 App 及相关服务所订立的协议。"
        "您在注册账号或使用本服务前，请仔细阅读并充分理解本协议内容；点击注册、登录或实际使用本服务，"
        "即视为您已同意接受本协议的约束。</p>",
    ),
    (
        "二、账号注册与安全",
        "<ul>"
        "<li>您应使用真实有效的手机号完成注册，并妥善保管账号与密码。</li>"
        "<li>您设置的昵称、头像等资料不得含有违法违规、侵犯他人权益或冒充他人的内容。</li>"
        "<li>因您主动泄露密码或保管不善导致的账号风险，由您自行承担；发现账号异常请及时联系运营团队。</li>"
        "</ul>",
    ),
    (
        "三、服务内容",
        "<p>菜好购为您提供生鲜菜品浏览、下单及订单状态查询等服务，具体服务内容以 App 实际提供的功能为准。"
        "我们可能根据业务发展对服务内容进行调整、升级或暂停，并会尽量提前在 App 内进行提示。</p>",
    ),
    (
        "四、用户行为规范",
        "<ul>"
        "<li>不得利用本服务从事任何违反法律法规、公序良俗或损害他人合法权益的行为。</li>"
        "<li>不得恶意刷单、虚假下单、扰乱正常经营秩序或实施其他影响平台稳定运行的行为。</li>"
        "<li>不得以任何方式干扰、破坏本服务的正常运行，或非法获取他人信息。</li>"
        "</ul>",
    ),
    (
        "五、订单与配送说明",
        "<p>菜品图片、价格、库存等信息以提交订单时页面展示为准。受生鲜商品特性影响，"
        "如遇缺货、质量问题或配送异常，我们将通过订单状态或 App 内通知与您沟通处理。"
        "在线支付功能上线前，订单支付方式以 App 实际页面说明为准。</p>",
    ),
    (
        "六、知识产权",
        "<p>菜好购 App 内的文字、图片、图标、界面设计及程序代码等内容的知识产权归菜好购或相关权利人所有。"
        "未经书面许可，任何单位或个人不得以任何方式复制、传播、修改或用于商业用途。</p>",
    ),
    (
        "七、免责与责任限制",
        "<p>因网络故障、设备故障、系统维护或不可抗力等原因导致服务暂时中断或数据延迟的，"
        "我们将尽力及时恢复，但在法律允许的范围内不承担由此产生的间接损失。"
        "因您违反本协议或相关规则给平台或第三方造成损失的，您应承担相应责任。</p>",
    ),
    (
        "八、协议的变更与终止",
        "<p>我们有权根据法律法规变化或业务需要对本协议进行修订，修订后的协议将在 App 内公布，"
        "公布后即生效。若您继续使用本服务，视为同意修订后的协议；若不同意，您可停止使用并申请注销账号。</p>",
    ),
    (
        "九、联系我们",
        "<p>如您对本协议有任何疑问、意见或建议，可通过 App 内「我的」页面或客服渠道与我们联系，"
        "我们会在合理期限内予以回复。</p>",
    ),
]

# ---------------------------------------------------------------------------
# 隐私政策内容
# ---------------------------------------------------------------------------
_PRIVACY_POLICY_SECTIONS: list[tuple[str, str]] = [
    (
        "一、我们收集的信息",
        "<ul>"
        "<li>账号信息：手机号、密码（仅保存加密后的哈希值）、昵称、头像。</li>"
        "<li>订单信息：您下单时填写的收货信息、送达时间、备注及订单状态。</li>"
        "<li>设备与日志信息：为保障服务安全与排查问题，我们可能记录必要的设备型号、系统版本与访问日志。</li>"
        "</ul>",
    ),
    (
        "二、信息的使用",
        "<p>我们仅在为您提供服务的必要范围内使用上述信息，包括：完成账号注册与登录、展示个人资料、"
        "处理与查询订单、发送订单状态通知、改进产品体验以及保障账号与平台安全。</p>",
    ),
    (
        "三、信息的存储与保护",
        "<p>您的信息将存储在中国境内的服务器上。我们采用加密存储、访问控制、权限隔离等合理措施保护您的信息安全，"
        "防止信息被未经授权地访问、泄露、篡改或毁损。仅在实现服务目的所必需的期限内保留您的信息，"
        "超出期限后将依法删除或匿名化处理。</p>",
    ),
    (
        "四、信息的共享与披露",
        "<p>除以下情形外，我们不会向第三方共享、转让或公开披露您的个人信息："
        "获得您的明确同意；为完成配送或支付等服务所必需向合作方提供必要信息；"
        "依据法律法规或有权机关的要求必须提供。</p>",
    ),
    (
        "五、您的权利",
        "<ul>"
        "<li>查询与更正：您可在「我的」页面查看并修改昵称、头像等个人资料。</li>"
        "<li>删除与注销：您可通过客服渠道申请删除个人信息或注销账号，我们将在核实身份后依法处理。</li>"
        "<li>撤回同意：您可通过停止使用服务或卸载 App 等方式撤回授权，但可能影响部分功能的正常使用。</li>"
        "</ul>",
    ),
    (
        "六、未成年人保护",
        "<p>我们非常重视对未成年人个人信息的保护。若您为未满十四周岁的未成年人，"
        "请在监护人的陪同下阅读本政策，并在取得监护人同意后使用本服务。</p>",
    ),
    (
        "七、政策更新",
        "<p>我们可能适时修订本隐私政策，修订后的内容将在 App 内公布。"
        "如修订涉及您的重大权益，我们会以显著方式提示您。若您继续使用本服务，即视为接受更新后的政策。</p>",
    ),
    (
        "八、联系我们",
        "<p>如您对本隐私政策或个人信息保护有任何疑问、投诉或建议，可通过 App 内「我的」页面或客服渠道联系我们，"
        "我们会在合理期限内予以处理并回复。</p>",
    ),
]


@router.get("/user", response_class=HTMLResponse, summary="用户服务协议")
async def user_agreement() -> HTMLResponse:
    """
    返回用户服务协议 HTML 页面，供 App WebView 展示。

    Returns:
        HTMLResponse: 移动端适配的协议网页
    """
    return HTMLResponse(
        content=_render_agreement_html(
            title="用户服务协议",
            effective_date=_EFFECTIVE_DATE,
            sections=_USER_AGREEMENT_SECTIONS,
        )
    )


@router.get("/privacy", response_class=HTMLResponse, summary="隐私政策")
async def privacy_policy() -> HTMLResponse:
    """
    返回隐私政策 HTML 页面，供 App WebView 展示。

    Returns:
        HTMLResponse: 移动端适配的协议网页
    """
    return HTMLResponse(
        content=_render_agreement_html(
            title="隐私政策",
            effective_date=_EFFECTIVE_DATE,
            sections=_PRIVACY_POLICY_SECTIONS,
        )
    )
