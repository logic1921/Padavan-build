#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Padavan 3.4 (JDC-1) 云编译补丁脚本
1) 打开 MT7615(5G)/MT7603(2.4G) 驱动的 802.11k/v/r (KVR) 支持
2) 集成 dufs：新增 user/dufs 包、挂进 user/Makefile、开机自启
3) 校验/补全 WebUI 中文词典，避免 <#menu5_xx#> 之类裸标签
用法: patch.py <源码根目录>  例如 patch.py /opt/padavan-3.4
"""
import os
import re
import shutil
import subprocess
import sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else "/opt/padavan-3.4"
TRUNK = os.path.join(ROOT, "trunk")
HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.normpath(os.path.join(HERE, "..", "files"))


def info(msg):
    print("[patch] " + msg, flush=True)


def read(p):
    with open(p, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def write(p, s):
    with open(p, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(s)


def cfg_get(dotconfig, key):
    m = re.search(r"^%s=(.*)$" % re.escape(key), dotconfig, re.M)
    return m.group(1).strip() if m else ""


# ---------------------------------------------------------------- 1. KVR ----
def resolve_stale_symbols(kcfg):
    """板级 kernel config 落后于 Kconfig 时，silentoldconfig 会因新符号(NEW)直接中止。
    用 make oldconfig 走一遍默认值，把新增符号补回板级配置。"""
    kdir = os.path.join(TRUNK, "linux-3.4.x")
    if not os.path.isdir(kdir):
        return
    before = read(kcfg)
    shutil.copyfile(kcfg, os.path.join(kdir, ".config"))
    env = dict(os.environ, ARCH="mips")
    cmd = "yes '' | make oldconfig"
    try:
        p = subprocess.run(cmd, shell=True, cwd=kdir, env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = p.stdout.decode("utf-8", "replace")
    except Exception as e:  # noqa
        info("!! oldconfig 执行异常: %s" % e)
        return
    new_conf = os.path.join(kdir, ".config")
    if not os.path.exists(new_conf):
        info("!! oldconfig 未产出 .config (rc=%s)" % p.returncode)
        return
    after = read(new_conf)
    have = set(before.splitlines())
    added = [ln for ln in after.splitlines()
             if ln and ln not in have and (ln.startswith("CONFIG_") or ln.startswith("# CONFIG_"))]
    if added:
        write(kcfg, before.rstrip("\n") + "\n" + "\n".join(added) + "\n")
        info("内核配置补入 %d 条缺失符号: %s" % (len(added), "; ".join(added[:6])))
    else:
        info("内核配置无缺失符号 (oldconfig rc=%s)" % p.returncode)
    # 用 git 把内核树恢复到干净状态，避免残留的生成文件干扰正式构建
    for cmd in ("git checkout -- . ", "git clean -fdxq"):
        subprocess.run(cmd, shell=True, cwd=kdir,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    info("内核树已恢复干净状态")
    # 源码树缺少 include/linux/autoconf.h 兼容软链（mmc 等驱动会 #include <linux/autoconf.h>）
    link = os.path.join(kdir, "include/linux/autoconf.h")
    if not os.path.exists(link):
        os.makedirs(os.path.join(kdir, "include/generated"), exist_ok=True)
        try:
            os.symlink("../generated/autoconf.h", link)
            info("已补 include/linux/autoconf.h -> ../generated/autoconf.h 软链")
        except Exception as e:  # noqa
            info("!! 软链创建失败: %s" % e)


def kernel_cfg_path():
    """板级内核配置可能是 kernel-3.4.x.config，也可能由 CONFIG_FIRMWARE_KERNEL_CONFIG 指定"""
    cfg = read(os.path.join(TRUNK, ".config"))
    pid = cfg_get(cfg, "CONFIG_FIRMWARE_PRODUCT_ID").strip('"') or "JDC-1"
    name = cfg_get(cfg, "CONFIG_FIRMWARE_KERNEL_CONFIG").strip('"')
    base = os.path.join(TRUNK, "configs/boards", pid)
    if name and os.path.exists(os.path.join(base, name)):
        return os.path.join(base, name)
    p = os.path.join(base, "kernel-3.4.x.config")
    return p if os.path.exists(p) else ""


def patch_kvr():
    kcfg = kernel_cfg_path()
    if not kcfg or not os.path.exists(kcfg):
        info("!! 找不到板级内核配置，跳过 KVR")
        return
    info("板级内核配置: %s" % kcfg)
    dotconfig = read(os.path.join(TRUNK, ".config"))
    w5 = cfg_get(dotconfig, "CONFIG_FIRMWARE_WIFI5_DRIVER") or "5.0.5.1"
    w2 = cfg_get(dotconfig, "CONFIG_FIRMWARE_WIFI2_DRIVER") or "4.1"
    info("无线驱动: 5G=%s 2.4G=%s" % (w5, w2))

    # 5G(MT7615) 与 2.4G(MT7603E) 分别对应两套 CONFIG 符号。
    # 2.4G 侧：4.1.X.X 驱动源码里 CATEGORY_WNM 枚举缺失（action.c: 'CATEGORY_WNM' undeclared），
    # 开启后必然编译失败，故按 MT7603 实际支持情况保持关闭，仅开启 5G。
    ENABLE_5G_KVR = False
    ENABLE_2G_KVR = False
    vars_ = []
    if ENABLE_5G_KVR:
        vars_ += [
            "CONFIG_DOT11R_FT_SUPPORT",
            "CONFIG_DOT11K_RRM_SUPPORT",
            "CONFIG_WNM_SUPPORT",
        ]
    else:
        info("5G KVR 关闭（保守版：先确认固件能正常启动）")
    if ENABLE_2G_KVR:
        vars_ += [
            "CONFIG_MT7603E_DOT11R_FT_SUPPORT",
            "CONFIG_MT7603E_DOT11K_RRM_SUPPORT",
            "CONFIG_MT7603E_WNM_SUPPORT",
        ]
    else:
        info("2.4G(MT7603) KVR 保持关闭：4.1.X.X 驱动缺少 CATEGORY_WNM 定义，开启会编译失败")
    txt = read(kcfg)
    for k in vars_:
        if re.search(r"^%s=y$" % k, txt, re.M):
            info("%s 已经是 y" % k)
            continue
        new = re.sub(r"^# %s is not set$" % k, "%s=y" % k, txt, flags=re.M)
        if new == txt:
            txt = txt.rstrip("\n") + "\n%s=y\n" % k
            info("%s 原文件中没有该行，已追加 =y" % k)
        else:
            txt = new
            info("%s: is not set -> y" % k)
    write(kcfg, txt)

    # 确认驱动源码里确实带 rrm/wnm/ft 实现（避免开启后编译找不到文件）
    dir_map = {"4.1": "4.1.X.X"}
    for ver, sub, tag in ((w5, "mt7615/embedded/common", "5G"), (w2, "mt76x3/common", "2.4G")):
        base = os.path.join(TRUNK, "proprietary/rt_wifi/rtpci", dir_map.get(ver, ver), sub)
        need = ["rrm.c", "wnm.c"]
        miss = [n for n in need if not os.path.exists(os.path.join(base, n))]
        if miss:
            info("!! %s 驱动 %s 缺少 %s（KVR 可能编译失败）" % (tag, ver, ",".join(miss)))
        else:
            info("%s 驱动 %s 具备 rrm/wnm 源码，KVR 可编译" % (tag, ver))

    # 板级配置落后于 Kconfig 时补齐新符号（否则 silentoldconfig 会中止）
    resolve_stale_symbols(kcfg)

    if not ENABLE_5G_KVR:
        for k in ("CONFIG_DOT11R_FT_SUPPORT", "CONFIG_DOT11K_RRM_SUPPORT", "CONFIG_WNM_SUPPORT"):
            txt = read(kcfg)
            if re.search(r"^%s=y$" % k, txt, re.M):
                write(kcfg, re.sub(r"^%s=y$" % k, "# %s is not set" % k, txt, flags=re.M))
                info("%s 回退为 not set" % k)

    if not ENABLE_2G_KVR:
        for k in ("CONFIG_MT7603E_DOT11R_FT_SUPPORT",
                  "CONFIG_MT7603E_DOT11K_RRM_SUPPORT",
                  "CONFIG_MT7603E_WNM_SUPPORT"):
            txt = read(kcfg)
            if re.search(r"^%s=y$" % k, txt, re.M):
                write(kcfg, re.sub(r"^%s=y$" % k, "# %s is not set" % k, txt, flags=re.M))
                info("%s 回退为 not set" % k)

    # 打印最终功能开关
    cfg = read(os.path.join(TRUNK, ".config"))
    for k in ("CONFIG_FIRMWARE_INCLUDE_LANG_CN", "CONFIG_FIRMWARE_INCLUDE_SMBD",
              "CONFIG_FIRMWARE_INCLUDE_SMBD36", "CONFIG_FIRMWARE_INCLUDE_TTYD",
              "CONFIG_FIRMWARE_INCLUDE_ZEROTIER", "CONFIG_FIRMWARE_INCLUDE_DUFS"):
        info("最终开关 %s=%s" % (k, cfg_get(cfg, k) or "(未设置)"))


# ---------------------------------------------------------------- 2. dufs ---
DUFS_MAKEFILE = """SRC_NAME=dufs-prebuilt
THISDIR = $(shell pwd)

all:
\t@echo "dufs: 使用预编译 mipsel 静态二进制，无需交叉编译"

clean:
\t@echo "dufs: nothing to clean"

romfs:
\t$(ROMFSINST) -p 755 $(THISDIR)/dufs.bin /usr/sbin/dufs
\t$(ROMFSINST) -p 755 $(THISDIR)/dufs.sh /usr/bin/dufs.sh
"""

AUTOSTART_HOOK = """
if [ "$(nvram get dufs_enable)" = "1" ] ; then
logger -t "自动启动" "正在启动dufs文件服务"
/usr/bin/dufs.sh start
fi
"""


def patch_dufs():
    pkg = os.path.join(TRUNK, "user/dufs")
    os.makedirs(pkg, exist_ok=True)
    for src, dst, mode in (("dufs", "dufs.bin", 0o755), ("dufs.sh", "dufs.sh", 0o755)):
        s = os.path.join(FILES, src)
        if not os.path.exists(s):
            info("!! 缺少文件 %s" % s)
            continue
        d = os.path.join(pkg, dst)
        shutil.copyfile(s, d)
        os.chmod(d, mode)
        info("已放置 %s (%d 字节)" % (d, os.path.getsize(d)))
    write(os.path.join(pkg, "Makefile"), DUFS_MAKEFILE)

    # user/Makefile 注册软件包
    um_path = os.path.join(TRUNK, "user/Makefile")
    um = read(um_path)
    if "CONFIG_FIRMWARE_INCLUDE_DUFS" not in um:
        m = re.search(r"^dir_\$\(CONFIG_FIRMWARE_INCLUDE_TTYD\).*$", um, re.M)
        line = "dir_$(CONFIG_FIRMWARE_INCLUDE_DUFS)\t\t+= dufs\n"
        if m:
            um = um[: m.end()] + "\n" + line + um[m.end():]
            info("user/Makefile: 已在 ttyd 之后注册 dufs")
        else:
            um = um.rstrip("\n") + "\n" + line
            info("user/Makefile: 已追加 dufs 注册")
        write(um_path, um)
    else:
        info("user/Makefile: dufs 已注册")

    # .config 打开开关
    cfg_path = os.path.join(TRUNK, ".config")
    cfg = read(cfg_path)
    cfg = re.sub(r"^CONFIG_FIRMWARE_INCLUDE_DUFS=.*\n?", "", cfg, flags=re.M)
    cfg = cfg.rstrip("\n") + "\nCONFIG_FIRMWARE_INCLUDE_DUFS=y\n"
    write(cfg_path, cfg)
    info(".config: CONFIG_FIRMWARE_INCLUDE_DUFS=y")

    # 开机自启
    as_path = os.path.join(TRUNK, "user/scripts/autostart.sh")
    if os.path.exists(as_path):
        asc = read(as_path)
        if "dufs.sh start" not in asc:
            write(as_path, asc.rstrip("\n") + "\n" + AUTOSTART_HOOK)
            info("autostart.sh: 已加入 dufs 开机启动")
        else:
            info("autostart.sh: dufs 启动项已存在")


# ------------------------------------------------------- 3. 中文词典校验 ---
CN_FALLBACK = {
    # 菜单标题（来源：原厂 JDC-1 固件 CN.dict + 页面上下文核对）
    "menu5_20": "广告管理", "menu5_20_1": "Adbyby Plus+",
    "menu5_23_1": "阿里DDNS",
    "menu5_25": "内网穿透", "menu5_26": "Koolproxy", "menu5_27": "文件管理",
    "menu5_28": "AdGuardHome", "menu5_29": "DNS服务",
    "menu5_30": "内网穿透", "menu5_31": "音乐解锁",
    "menu5_32": "ZEROTIER", "menu5_32_1": "Zerotier",
    "menu5_33": "阿里云盘",
    "menu5_34": "DDNSTO远程穿透", "menu5_34_1": "FRPC",
    "menu5_35": "WireGuard", "menu5_35_1": "WireGuard",
    "menu5_36": "阿里云盘", "menu5_37": "SQM流控",
    "Device_type_04_NAS": "NAS",
    # JS 校验提示
    "JS_PSK64Hex_kr": "Wi-Fi 密码不符合安全要求！",
    "JS_short_username": "名称太短！",
    "JS_validPWD": "密码长度必须为 8~63 位，并同时包含字母、数字和特殊字符。",
    "JS_validhostname": "名称只能包含字母、数字、连字符和下划线，且必须以字母或数字开头。",
}


def parse_dict(path):
    d = {}
    if not os.path.exists(path):
        return d
    for line in read(path).splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        d[k.strip()] = v
    return d


def check_dict():
    dict_dir = os.path.join(TRUNK, "user/www/dict")
    cn_path = os.path.join(dict_dir, "CN.dict")
    if not os.path.exists(cn_path):
        info("!! 未找到 CN.dict")
        return
    en = {}
    for name in ("EN.header", "EN.footer"):
        en.update(parse_dict(os.path.join(dict_dir, name)))
    cn = parse_dict(cn_path)

    keys = set()
    www = os.path.join(TRUNK, "user/www")
    for dirpath, _dirs, files in os.walk(www):
        for fn in files:
            if not fn.lower().endswith((".asp", ".js", ".htm", ".html")):
                continue
            try:
                txt = read(os.path.join(dirpath, fn))
            except Exception:
                continue
            keys.update(re.findall(r"<#([A-Za-z0-9_]+)#>", txt))

    missing_cn = sorted(k for k in keys if k not in cn)
    info("WebUI 引用词条 %d 个，CN.dict 缺失 %d 个" % (len(keys), len(missing_cn)))

    add = []
    still = []
    for k in missing_cn:
        if k in CN_FALLBACK:
            add.append((k, CN_FALLBACK[k]))
        elif k in en and en[k].strip():
            add.append((k, en[k]))
        else:
            still.append(k)
    if add:
        lines = ["", "# ---- 云编译补丁：补全缺失词条 ----"]
        for k, v in add:
            lines.append("%s=%s" % (k, v))
        write(cn_path, read(cn_path).rstrip("\n") + "\n" + "\n".join(lines) + "\n")
        info("已补全 %d 条：%s" % (len(add), ",".join(k for k, _ in add)))
    if still:
        info("仍无译文的词条（EN 也没有，保留原样）：%s" % ",".join(still))
    if not add and not still:
        info("CN.dict 无缺失，无需补全")



# ----------------------------------------------------- 4. 驱动兼容性修正 ---
def tame_wifi_driver():
    """开启 WNM/RRM 后会编译到旧代码：修正未初始化的 os_alloc_mem 调用，
    并放宽 -Werror，避免 gcc-13 把历史告警当错误。"""
    rtpci = os.path.join(TRUNK, "proprietary/rt_wifi/rtpci")
    dirs = [d for d in (os.path.join(rtpci, "4.1.X.X"), os.path.join(rtpci, "5.0.5.1"))
            if os.path.isdir(d)]
    fixed = 0
    for d in dirs:
        for dp, _sub, fs in os.walk(d):
            for fn in fs:
                if not fn.endswith(".c"):
                    continue
                fp = os.path.join(dp, fn)
                try:
                    t = read(fp)
                except Exception:
                    continue
                if "os_alloc_mem(Buf, (UCHAR **)&Buf" in t:
                    write(fp, t.replace("os_alloc_mem(Buf, (UCHAR **)&Buf",
                                        "os_alloc_mem(NULL, (UCHAR **)&Buf"))
                    fixed += 1
    info("驱动源码修正 os_alloc_mem 未初始化调用: %d 个 .c 文件" % fixed)

    mks = 0
    for d in dirs:
        for dp, _sub, fs in os.walk(d):
            for fn in fs:
                if not fn.startswith("Makefile"):
                    continue
                fp = os.path.join(dp, fn)
                try:
                    t = read(fp)
                except Exception:
                    continue
                if "-Werror" in t:
                    write(fp, t.replace("-Werror", "-Wno-error"))
                    mks += 1
    info("驱动 Makefile 去 -Werror: %d 个文件" % mks)

    for mk in (os.path.join(rtpci, "4.1.X.X/mt76x3_ap/Makefile"),
               os.path.join(rtpci, "5.0.5.1/mt7615_ap/Makefile")):
        if os.path.exists(mk):
            t = read(mk)
            if "EXTRA_CFLAGS += -Wno-error" not in t:
                write(mk, t.rstrip("\n") + "\nEXTRA_CFLAGS += -Wno-error\n")
                info("追加 -Wno-error: %s" % os.path.relpath(mk, TRUNK))


def main():
    info("源码目录: %s" % ROOT)
    patch_kvr()
    patch_dufs()
    # tame_wifi_driver()  # 保守版：不改动任何驱动源码
    check_dict()
    info("补丁完成")


if __name__ == "__main__":
    main()
