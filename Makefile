ROOT := $(CURDIR)
OWRT_VERSION ?= 24.10.0
OWRT_DIR ?= $(ROOT)/.build/openwrt
TARGET ?= x86_64

.PHONY: help sync prepare config build clean shell check

help:
	@echo "EdgeWRT OpenWrt 固件封装工程"
	@echo ""
	@echo "可用命令："
	@echo "  make sync                      从 WSL 主机 /opt/EdgeWRT 同步业务代码"
	@echo "  make check                     检查构建依赖与官方包可用性"
	@echo "  make prepare                   拉取 OpenWrt 24.10 源码并初始化 feeds"
	@echo "  make config TARGET=x86_64      生成指定目标配置（x86_64 | arm64）"
	@echo "  make build TARGET=x86_64       编译固件"
	@echo "  make shell                     进入 OpenWrt 构建环境"
	@echo "  make clean                     清理中间产物（保留已同步业务代码）"
	@echo ""
	@echo "当前配置：OWRT_VERSION=$(OWRT_VERSION) TARGET=$(TARGET)"

sync:
	@bash scripts/sync-app.sh

check:
	@bash scripts/check-deps.sh

prepare:
	@bash scripts/prepare.sh $(OWRT_VERSION)

config:
	@bash scripts/build.sh config $(TARGET)

build:
	@bash scripts/build.sh build $(TARGET)

shell:
	@cd $(OWRT_DIR) && bash

clean:
	rm -rf $(ROOT)/.build
	rm -f $(OWRT_DIR)/.config.old
	@echo "已清理 .build，app/ 与 output/ 保留"
