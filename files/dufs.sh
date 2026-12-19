#!/bin/sh
# dufs 轻量文件服务器（mipsel 静态 musl 二进制）启停脚本
# 集成位置：/usr/sbin/dufs（二进制）、/usr/bin/dufs.sh（本脚本）
# 默认端口 5000，默认账号 admin/admin（可在后台 nvram 修改，见下方变量）
PATH=/usr/sbin:/usr/bin:/sbin:/bin
BIN=/usr/sbin/dufs
FARM=/tmp/dufs_root

port=$(nvram get dufs_port)
[ -z "$port" ] && port=5000
paths=$(nvram get dufs_path)
[ -z "$paths" ] && paths="/mnt"
user=$(nvram get dufs_user)
[ -z "$user" ] && user=admin
pass=$(nvram get dufs_pass)
[ -z "$pass" ] && pass=admin

func_start() {
	killall dufs 2>/dev/null
	sleep 1

	args="-p $port --allow-upload --allow-delete --allow-search --allow-archive --hidden=.*"

	case "$paths" in
	*" "*)
		# 多个目录：dufs 单根限制，用符号链接聚合到 /tmp/dufs_root
		rm -rf $FARM
		mkdir -p $FARM
		for p in $paths ; do
			[ -d "$p" ] || mkdir -p "$p" 2>/dev/null
			[ -d "$p" ] || continue
			ln -sfn "$p" "$FARM/$(basename "$p")"
		done
		root=$FARM
		;;
	*)
		[ -d "$paths" ] || mkdir -p "$paths" 2>/dev/null
		root=$paths
		;;
	esac

	$BIN $args -a "$user:$pass@/:rw" "$root" >/tmp/dufs.log 2>&1 &
	sleep 2

	if [ -n "$(pidof dufs)" ] ; then
		nvram set dufs_status=1
		logger -t "【dufs】" "已启动，端口 $port，根目录 $paths，账号 $user"
	else
		nvram set dufs_status=0
		logger -t "【dufs】" "启动失败，请查看 /tmp/dufs.log"
	fi
}

func_stop() {
	killall dufs 2>/dev/null
	sleep 1
	killall -9 dufs 2>/dev/null
	rm -rf $FARM
	nvram set dufs_status=0
}

case "$1" in
start)
	func_start
	;;
stop)
	func_stop
	;;
restart)
	func_stop
	func_start
	;;
status)
	[ -n "$(pidof dufs)" ] && echo 1 || echo 0
	;;
*)
	echo "Usage: $0 { start | stop | restart | status }"
	exit 1
	;;
esac
