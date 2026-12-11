include $(TOPDIR)/rules.mk

PKG_NAME:=pcre
PKG_VERSION:=8.45
PKG_RELEASE:=1

PKG_SOURCE:=pcre-$(PKG_VERSION).tar.bz2
# OpenWrt 24.10 只提供 pcre2，Suricata 6.x 需要 pcre1 (pcre.h)，
# 故自建轻量 pcre1 包供 IPS 使用。sourceforge 为官方发布镜像。
PKG_SOURCE_URL:=https://sourceforge.net/projects/pcre/files/pcre/$(PKG_VERSION)/
PKG_HASH:=skip

PKG_BUILD_DEPENDS:=libtool
PKG_INSTALL:=1

include $(INCLUDE_DIR)/package.mk

CONFIGURE_ARGS += \
	--disable-cpp \
	--enable-utf8 \
	--enable-pcre8 \
	--disable-pcre16 \
	--disable-pcre32 \
	--enable-jit

define Package/pcre
  SECTION:=libs
  CATEGORY:=Libraries
  TITLE:=Perl Compatible Regular Expressions library (v1, pcre.h)
endef

define Package/pcre/description
	PCRE1 library providing pcre.h, required by Suricata 6.x.
	OpenWrt 24.10 ships pcre2 only, which is API-incompatible.
endef

define Build/InstallDev
	$(INSTALL_DIR) $(1)/usr/include
	$(CP) $(PKG_INSTALL_DIR)/usr/include/pcre*.h $(1)/usr/include/
	$(INSTALL_DIR) $(1)/usr/lib
	$(CP) $(PKG_INSTALL_DIR)/usr/lib/libpcre*.a $(1)/usr/lib/
	$(CP) $(PKG_INSTALL_DIR)/usr/lib/libpcre*.so* $(1)/usr/lib/ 2>/dev/null || true
	$(CP) $(PKG_INSTALL_DIR)/usr/lib/pkgconfig $(1)/usr/lib/
endef

define Package/pcre/install
	$(INSTALL_DIR) $(1)/usr/lib
	$(CP) $(PKG_INSTALL_DIR)/usr/lib/libpcre.so.* $(1)/usr/lib/
endef

$(eval $(call BuildPackage,pcre))
