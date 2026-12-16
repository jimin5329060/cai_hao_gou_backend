"""
对象存储模块
============

职责：
    封装图片/语音上传到对象存储（MinIO / 腾讯云 COS / 阿里云 OSS）的逻辑。
    三者都兼容 Amazon S3 协议，因此统一用 boto3（S3 客户端）访问，
    只需改配置即可切换服务，不用改代码。

使用方式：
    接口层（api）收到上传的图片/语音后，调用 upload_image / upload_voice 得到
    可访问的 URL，再把该 URL 存进菜品 image 或客服消息 voice_url 字段。

说明：
    - MinIO 需要 path-style 寻址（OSS_USE_PATH_STYLE=True），
      即 URL 形如 http://host:9000/bucket/key；
    - 云厂商 COS/OSS 通常用 virtual-hosted 风格（OSS_USE_PATH_STYLE=False）。
"""

import uuid

import boto3
from botocore.config import Config

from app.core.config import settings


def _build_client():
    """
    创建并返回一个 S3 客户端。

    Returns:
        boto3 S3 客户端实例

    说明：
        - endpoint_url：存储服务地址（MinIO 为 http://ip:9000，COS/OSS 为 https 域名）
        - signature_version="s3v4"：使用 S3 V4 签名，MinIO 与云厂商都支持
        - addressing_style：True 用 path 风格（MinIO 必须），False 用虚拟主机风格
    """
    return boto3.client(
        "s3",
        endpoint_url=settings.OSS_ENDPOINT,
        aws_access_key_id=settings.OSS_ACCESS_KEY,
        aws_secret_access_key=settings.OSS_SECRET_KEY,
        region_name=settings.OSS_REGION,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path" if settings.OSS_USE_PATH_STYLE else "virtual"},
        ),
    )


# 复用一个全局客户端：boto3 客户端创建有一定开销，且本身线程安全，
# 无需每次上传都重新创建。
_s3_client = _build_client()


def _upload_bytes(
    data: bytes,
    content_type: str,
    suffix: str,
    folder: str,
) -> str:
    """
    上传任意二进制文件到对象存储，返回其公网可访问 URL（内部共用实现）。

    Args:
        data: 文件二进制内容
        content_type: MIME 类型，如 image/jpeg、audio/mp4
        suffix: 文件后缀（含点）
        folder: 对象存储中的分类目录

    Returns:
        str: 可直接访问的文件 URL

    说明：
        - 文件名用 uuid 生成，避免同名覆盖、也避免暴露原始文件名；
        - 文件按 folder 分目录存放，便于分类管理；
        - 返回 URL 由「公开访问基础地址 + key」拼成，要求存储桶已设为可匿名读。
    """
    # 生成不重复的对象 key，例如 dishes/3f2a9c...d1.jpg 或 customer-service/xxx.m4a
    key = f"{folder}/{uuid.uuid4().hex}{suffix}"

    # 上传对象：Bucket 为存储桶，Key 为对象路径，Body 为内容，ContentType 影响浏览器如何展示
    _s3_client.put_object(
        Bucket=settings.OSS_BUCKET,
        Key=key,
        Body=data,
        ContentType=content_type,
    )

    # 拼接公开访问地址（去掉可能的尾部斜杠，避免出现 //）
    return f"{settings.OSS_PUBLIC_BASE_URL.rstrip('/')}/{key}"


def upload_image(
    data: bytes,
    content_type: str,
    suffix: str = ".jpg",
    folder: str = "dishes",
) -> str:
    """
    上传一张图片到对象存储，返回其公网可访问的 URL。

    Args:
        data: 图片二进制内容
        content_type: MIME 类型，如 image/jpeg、image/png
        suffix: 文件后缀（含点），根据原始文件名推断，默认 .jpg
        folder: 对象存储中的分类目录，默认 dishes（菜品图），
            用户头像传 avatars，便于按业务分类管理

    Returns:
        str: 可直接访问的图片 URL
    """
    return _upload_bytes(data, content_type, suffix, folder)


def upload_voice(
    data: bytes,
    content_type: str,
    suffix: str = ".m4a",
    folder: str = "customer-service-voice",
) -> str:
    """
    上传一段语音到对象存储，返回其公网可访问的 URL。

    与 upload_image 复用同一套 S3 上传逻辑，只是默认后缀与目录按语音场景设置；
    客服语音上传时传 folder="customer-service-voice"，便于按业务分类管理。

    Args:
        data: 语音二进制内容
        content_type: MIME 类型，如 audio/mp4、audio/mpeg
        suffix: 文件后缀（含点），根据录音格式推断，默认 .m4a
        folder: 对象存储中的分类目录，默认 customer-service-voice

    Returns:
        str: 可直接访问的语音 URL
    """
    return _upload_bytes(data, content_type, suffix, folder)
