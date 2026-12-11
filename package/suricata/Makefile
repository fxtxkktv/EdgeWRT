include $(TOPDIR)/rules.mk

PKG_NAME:=suricata
PKG_VERSION:=7.0.8
PKG_RELEASE:=1

PKG_SOURCE:=suricata-$(PKG_VERSION).tar.gz
PKG_SOURCE_URL:=https://www.openinfosecfoundation.org/download/
# 首次构建请填入实际哈希：make -C . package/suricata/download 后查看提示
PKG_HASH:=skip

PKG_BUILD_DEPENDS:=libtool autoconf automake pkg-config
PKG_FIXUP:=autoreconf
PKG_INSTALL:=1

include $(INCLUDE_DIR)/package.mk

define Package/suricata
  SECTION:=net
  CATEGORY:=Network
  SUBMENU:=Firewall
  TITLE:=Suricata network IPS (NFQUEUE inline mode)
  DEPENDS:=+libpcap +libyaml +jansson +libpcre2 +libnetfilter-queue \
	+libnetfilter-log +libnfnetlink +libopenssl +zlib +libmagic +libelf
endef

define Package/suricata/description
	Suricata IDS/IPS used by EdgeWRT. Official OpenWrt 24.10 feed does not
	ship suricata, so it is built here with NFQUEUE support for inline IPS.
endef

# Suricata 7.x 强制依赖 Rust（MSRV 1.63）；OpenWrt 交叉工具链不含 rustc，
# 使用开发机 apt 安装的 host rustc（>=1.63），其编译产物为纯 Rust 静态库，
# 再链接进 C 目标二进制。需确保 build.sh 中 PATH 可见 host rustc/cargo。
CONFIGURE_ARGS += \
	--enable-nfqueue \
	--disable-shared \
	--enable-static \
	--disable-lua \
	--disable-geoip \
	--disable-unix-socket \
	--with-libpcap-includes="$(STAGING_DIR)/usr/include" \
	--with-libpcap-libraries="$(STAGING_DIR)/usr/lib" \
	--with-libpcre2-includes="$(STAGING_DIR)/usr/include" \
	--with-libpcre2-libraries="$(STAGING_DIR)/usr/lib"

# 交叉编译时 Suricata 把 Rust target 设为 ${host_alias}（x86_64-openwrt-linux），
# 系统 rustc 不认识该 triplet；且 OpenWrt 目标用 musl libc，Rust std 必须匹配，
# 否则链接期出现 lseek64/stat64 等 glibc 符号缺失。
# 方案：configure 之后把生成的 Makefile 中 triplet 统一替换为
# x86_64-unknown-linux-musl，并使用 rustup 安装的带 musl std 的 cargo/rustc。
# 需在开发机预装：rustup + rustup target add x86_64-unknown-linux-musl。
RUSTUP_BIN ?= /root/.cargo/bin
# Suricata 的 rust/Makefile 会把 target 设为 configure 的 host_alias。
# x86_64 用 x86_64-unknown-linux-musl，armsr/armv8 用 aarch64-unknown-linux-musl，
# 两者都与 OpenWrt 的 musl libc 匹配，避免链接期 glibc 符号缺失。
RUST_TARGET := $(if $(CONFIG_aarch64),aarch64-unknown-linux-musl,x86_64-unknown-linux-musl)
export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER := $(TARGET_CROSS)gcc
export CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER := $(TARGET_CROSS)gcc
define Build/Configure
	$(call Build/Configure/Default)
	find $(PKG_BUILD_DIR) -name 'Makefile' -type f -exec \
		sed -i -e 's|x86_64-openwrt-linux-gnu|$(RUST_TARGET)|g' \
		       -e 's|x86_64-openwrt-linux/|$(RUST_TARGET)/|g' \
		       -e 's|aarch64-openwrt-linux-gnu|$(RUST_TARGET)|g' \
		       -e 's|aarch64-openwrt-linux/|$(RUST_TARGET)/|g' \
		       -e 's|/usr/bin/cargo|$(RUSTUP_BIN)/cargo|g' \
		       -e 's|/usr/bin/rustc|$(RUSTUP_BIN)/rustc|g' {} +
	rm -rf $(PKG_BUILD_DIR)/rust/target
endef

define Package/suricata/install
	$(INSTALL_DIR) $(1)/usr/bin
	$(INSTALL_BIN) $(PKG_INSTALL_DIR)/usr/bin/suricata $(1)/usr/bin/suricata
	$(INSTALL_DIR) $(1)/etc/init.d
	$(INSTALL_BIN) ./files/etc/init.d/suricata $(1)/etc/init.d/suricata
	$(INSTALL_DIR) $(1)/etc/config
	$(INSTALL_DATA) ./files/etc/config/suricata $(1)/etc/config/suricata
	$(INSTALL_DIR) $(1)/etc/suricata
	$(INSTALL_DATA) ./files/etc/suricata/suricata.yaml $(1)/etc/suricata/suricata.yaml
	# 规则目录由 suricata init 脚本在首次启动时于 /var 下创建，
	# 这里不预建，避免与 OpenWrt rootfs 的 /var 符号链接冲突。
endef

$(eval $(call BuildPackage,suricata))
