#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对业务代码应用 OpenWrt 原生化改造。

用法: python3 compat/patches/apply.py [app目录]
默认目录: package/edgewrt/files/app

规则分两类：
  AUTO   - 安全、语义等价的替换，自动执行
  MANUAL - 语义发生变化，只报告，需要人工确认后手工处理
"""
import os
import shutil
import sys

# (文件, 类型, 参数, 说明)
AUTO_RULES = [
    # --- Web 层并发与品牌化基础 ---
    ('main.py', 'ensure_replace',
     ("import bottle\n"
      "from bottle import run,default_app\n"
      "from beaker.middleware import SessionMiddleware\n"
      "\n"
      "from ssl import PROTOCOL_SSLv23\n"
      "from gevent import monkey,ssl\n"
      "monkey.patch_all(ssl=True)\n",
      "# gevent 必须在 bottle/beaker 之前打补丁，否则 Bottle 的 response\n"
      "# 使用线程局部变量，在 gevent 并发请求间共享，导致响应体与 Content-Type 错位。\n"
      "from gevent import monkey, ssl\n"
      "monkey.patch_all(ssl=True)\n"
      "\n"
      "import bottle\n"
      "from bottle import run,default_app\n"
      "from beaker.middleware import SessionMiddleware\n"
      "\n"
      "from ssl import PROTOCOL_SSLv23\n"),
     'gevent 补丁前置，避免并发响应串台'),

    ('tools/Login.py', 'ensure_replace',
     ("import Global as gl\n"
      "\n"
      "\n"
      "keys = AppServer().getConfValue('keys','passkey')\n",
      "import Global as gl\n"
      "\n"
      "try:\n"
      "    from edgewrt_native import brand_name\n"
      "except ImportError:                       # 开发机未安装原生适配层时回退\n"
      "    brand_name = None\n"
      "\n"
      "\n"
      "def _site_name():\n"
      "    default = AppServer().getConfValue('site', 'sitename')\n"
      "    return brand_name(default) if brand_name else default\n"
      "\n"
      "\n"
      "keys = AppServer().getConfValue('keys','passkey')\n"),
     '品牌名优先读取 UCI'),
    ('tools/Login.py', 'ensure_replace',
     ("    s['sitename'] = AppServer().getConfValue('site','sitename')\n",
      "    s['sitename'] = _site_name()\n"),
     '登录页品牌名走统一入口'),

    ('tools/System.py', 'ensure_replace',
     ("@route('/systeminfo',method=\"POST\")\n"
      "@checkLogin\n"
      "def do_systeminfo():\n"
      "    \"\"\"系统资源图表：直接采样 /proc，兼容 OpenWrt，无需预置 resData。\"\"\"\n"
      "    try:\n"
      "        return json.dumps(\n"
      "            {'resultCode': 0, 'result': [True, _chart_history()]},\n"
      "            cls=JSONEncoder)\n"
      "    except Exception as e:\n"
      "        return json.dumps(\n"
      "            {'resultCode': 0, 'result': [False, str(e)]}, cls=JSONEncoder)\n",
      "def _chart_payload():\n"
      "    \"\"\"系统资源图表：直接采样 /proc，兼容 OpenWrt，无需预置 resData。\"\"\"\n"
      "    try:\n"
      "        return {'resultCode': 0, 'result': [True, _chart_history()]}\n"
      "    except Exception as e:\n"
      "        return {'resultCode': 0, 'result': [False, str(e)]}\n"
      "\n"
      "\n"
      "@route('/systeminfo',method=\"POST\")\n"
      "@checkLogin\n"
      "def do_systeminfo():\n"
      "    \"\"\"兼容旧前端的图表接口。\"\"\"\n"
      "    response.content_type = 'application/json; charset=utf-8'\n"
      "    return json.dumps(_chart_payload(), cls=JSONEncoder)\n"
      "\n"
      "\n"
      "@route('/api/chart/history', method=['GET', 'POST'])\n"
      "@checkLogin\n"
      "def api_chart_history():\n"
      "    \"\"\"品牌路由系统统一图表数据接口。\"\"\"\n"
      "    response.content_type = 'application/json; charset=utf-8'\n"
      "    return json.dumps(_chart_payload(), cls=JSONEncoder)\n"),
     '图表接口独立并显式返回 JSON'),

    ('views/system/systeminfo.tpl', 'ensure_replace',
     ("    function refreshOnTime() {\n",
      "    function showChartError(message) {\n"
      "        ['echartsLine1', 'echartsLine2', 'echartsLine3', 'echartsLine4'].forEach(function (id) {\n"
      "            var dom = document.getElementById(id);\n"
      "            if (!dom) return;\n"
      "            try {\n"
      "                var inst = window.echarts && echarts.getInstanceByDom ? echarts.getInstanceByDom(dom) : null;\n"
      "                if (inst) inst.dispose();\n"
      "            } catch (e) {}\n"
      "            dom.innerHTML = '<div style=\"height:100%;display:flex;align-items:center;justify-content:center;color:#999;font-size:13px;\">' + message + '</div>';\n"
      "        });\n"
      "    }\n"
      "\n"
      "    function refreshOnTime() {\n"),
     '图表失败提示'),
    ('views/system/systeminfo.tpl', 'ensure_replace',
     ("            url: '/systeminfo',\n", "            url: '/api/chart/history',\n"),
     '图表接口指向独立 API'),
    ('views/system/systeminfo.tpl', 'ensure_replace',
     ("                var result = data;\n"
      "                if (!result) {\n"
      "                    console.error('未接收到有效JSON数据');\n"
      "                    return;\n"
      "                }\n"
      "                //console.log(result);\n"
      "                if (result.resultCode == '1') {\n"
      "                    console.log(result.result);\n"
      "                    return 0\n"
      "                };\n",
      "                var result = data;\n"
      "                if (!result || result.resultCode != 0 || !result.result ||\n"
      "                    !result.result[1] || !result.result[1].length) {\n"
      "                    showChartError('暂无图表数据');\n"
      "                    console.error('图表数据无效:', result);\n"
      "                    return;\n"
      "                }\n"),
     '图表数据结构校验'),
    ('views/system/systeminfo.tpl', 'ensure_replace',
     ("            error: function (xhr, status, error) {\n"
      "                console.error('获取图表数据失败:', error);\n"
      "            }\n",
      "            error: function (xhr, status, error) {\n"
      "                showChartError('图表数据加载失败，稍后重试');\n"
      "                console.error('获取图表数据失败:', error);\n"
      "            }\n"),
     '图表请求失败兜底'),
    ('views/system/systeminfo.tpl', 'ensure_replace',
     ("    function createEcharts() {\n"
      "        creatNetEcharts();\n",
      "    function createEcharts() {\n"
      "        ['echartsLine1', 'echartsLine2', 'echartsLine3', 'echartsLine4'].forEach(function (id) {\n"
      "            var dom = document.getElementById(id);\n"
      "            if (dom) dom.innerHTML = '';\n"
      "        });\n"
      "        creatNetEcharts();\n"),
     '图表重绘前清理提示'),

    # --- 绝对命令路径改为 PATH 查找（OpenWrt busybox 布局不同）---
    ('libs/Functions.py', 'replace',
     ('/usr/bin/cp', 'cp'), '去掉 Debian 绝对路径'),
    ('libs/Functions.py', 'replace',
     ('/usr/bin/mkdir', 'mkdir'), '去掉 Debian 绝对路径'),
    ('tools/System.py', 'replace',
     ('/bin/rm', 'rm'), '去掉 Debian 绝对路径'),
    ('tools/System.py', 'replace',
     ('/usr/bin/unzip', 'unzip'), '使用 OpenWrt unzip'),

    # --- busybox 可能不带 timeout，避免系统信息页出现命令错误 ---
    ('libs/Functions.py', 'replace',
     ("self.gettuplerst('timeout 30 %s/sbin/edgewrt-service vpnconn restart %s' % (gl.get_value('wkdir'),opts.get('tunid')))",
      "self.gettuplerst('if command -v timeout >/dev/null 2>&1; then timeout 30 %s/sbin/edgewrt-service vpnconn restart %s; else %s/sbin/edgewrt-service vpnconn restart %s; fi' % (gl.get_value('wkdir'),opts.get('tunid'),gl.get_value('wkdir'),opts.get('tunid')))"),
     'busybox 无 timeout 时直连 edgewrt-service vpnconn'),
    ('libs/Functions.py', 'replace',
     ("x,y=cmds.gettuplerst('timeout 8 occtl show status')",
      "x,y=cmds.gettuplerst('if command -v timeout >/dev/null 2>&1; then timeout 8 occtl show status; else occtl show status; fi')"),
     'busybox 无 timeout 时直连 occtl'),

    # --- GNU passwd 专有参数改为 busybox 兼容写法 ---
    ('libs/Functions.py', 'replace',
     ('passwd admin --stdin <<< %s', 'echo %s | chpasswd'),
     'busybox 不支持 --stdin'),

    # --- shell 语法：GNU grep -P 改为 busybox 兼容的 -oE ---
    ('sbin/network-rule.sh', 'replace',
     ("grep -Po '(?<=\\()[^)]+(?=\\))'",
      "grep -oE '\\([^)]+\\)'|sed 's/[()]//g'"),
     'busybox grep 不支持 -P'),

    # --- venv 全部改为系统 python3（OpenWrt 无 venv，python3 由 opkg 提供）---
    # 对所有 sbin/*.sh 生效：删除 activate、pytools 指向系统 python3
    ('sbin/ocservconn.sh', 'line_drop', 'source $wkdir/venv/bin/activate', '系统 python3'),
    ('sbin/ocservconn.sh', 'replace', ('pytools="$wkdir/venv/bin/python"', 'pytools=python3'),
     '系统 python3'),
    ('sbin/network-rule.sh', 'line_drop', 'source $wkdir/venv/bin/activate', '系统 python3'),
    ('sbin/network-rule.sh', 'replace', ('pytools="$wkdir/venv/bin/python"', 'pytools=python3'),
     '系统 python3'),
    ('sbin/network-rule.sh', 'line_drop', 'source $wkdir/venv/bin/activate', '系统 python3'),
    ('sbin/network-rule.sh', 'replace', ('pytools="$wkdir/venv/bin/python"', 'pytools=python3'),
     '系统 python3'),

    # --- 可写目录重定向到 overlay（squashfs rootfs 只读）---
    # main.py 原本把 data/logs/run/config/certs 都放在代码目录下，
    # OpenWrt squashfs 只读，改用 EDGEWRT_DATADIR 环境变量指向 /overlay/edgewrt。
    ('main.py', 'replace',
     ("gl.set_value('confdir', '%s/config' % pro_path)  # 修改为指向config子目录\n"
      "gl.set_value('certdir','%s/certs' % pro_path)\n"
      "gl.set_value('plgdir','%s/plugins' % pro_path)\n"
      "gl.set_value('tempdir','%s/template' % pro_path)\n"
      "gl.set_value('datadir','%s/data' % pro_path)\n"
      "gl.set_value('assets','%s/assets' % pro_path)\n"
      "gl.set_value('vwdir','%s/views' % pro_path)\n"
      "gl.set_value('logdir','%s/logs' % pro_path)\n"
      "gl.set_value('rundir','%s/run' % pro_path)",
      "# OpenWrt: 可写目录重定向到 overlay（squashfs 只读）\n"
      "_rw = os.environ.get('EDGEWRT_DATADIR', pro_path)\n"
      "gl.set_value('confdir', '%s/config' % _rw)\n"
      "gl.set_value('certdir','%s/certs' % _rw)\n"
      "gl.set_value('plgdir','%s/plugins' % pro_path)\n"
      "gl.set_value('tempdir','%s/template' % pro_path)\n"
      "gl.set_value('datadir','%s/data' % _rw)\n"
      "gl.set_value('assets','%s/assets' % pro_path)\n"
      "gl.set_value('vwdir','%s/views' % pro_path)\n"
      "gl.set_value('logdir','%s/logs' % _rw)\n"
      "gl.set_value('rundir','%s/run' % _rw)"),
     '可写目录指向 overlay'),

    # --- 网络接口页面改用 netifd/ubus/uci 数据源 ---
    ('tools/Network.py', 'ensure_replace',
     ("from Functions import wrtlog,cmdhandle,netModule,writeNIconf,writeUTMconf,writeDNSconf,writeROUTEconf,JSONEncoder\n",
      "from Functions import wrtlog,cmdhandle,netModule,writeNIconf,writeUTMconf,writeDNSconf,writeROUTEconf,JSONEncoder\n"
      "try:\n"
      "    from edgewrt_network import openwrt_iface_rows\n"
      "except Exception:\n"
      "    openwrt_iface_rows = None\n"),
     '注入 OpenWrt 原生网络数据源'),
    ('tools/Network.py', 'ensure_replace',
     ("    info={'interfaces':[]}\n    nilist = netmod.ShowAllfaces()",
      "    rows = openwrt_iface_rows() if openwrt_iface_rows else None\n"
      "    if rows is not None:\n"
      "        return template('showallfaces',session=s,msg={},info={'interfaces':rows})\n"
      "    info={'interfaces':[]}\n    nilist = netmod.ShowAllfaces()"),
     'showallface 使用 OpenWrt 原生接口数据'),
    ('tools/Network.py', 'ensure_replace',
     ("    info=[]\n    nilist = netmod.ShowAllfaces()",
      "    rows = openwrt_iface_rows() if openwrt_iface_rows else None\n"
      "    if rows is not None:\n"
      "        return json.dumps(rows, ensure_ascii=False, cls=JSONEncoder)\n"
      "    info=[]\n    nilist = netmod.ShowAllfaces()"),
     'getallfaces 使用 OpenWrt 原生接口数据'),

    # --- 授权模式：接入 Ofeng-License-Server，工具特征 EDGEWRT ---
    ('tools/Login.py', 'ensure_replace',
     ("from Functions import wrtlog,AppServer,LoginCls,cmdhandle,getdevsn,getLicense\n",
      "from Functions import wrtlog,AppServer,LoginCls,cmdhandle\n"
      "from ofeng_license import check_access as ofeng_license_check\n"),
     '登录模块注入 Ofeng 授权状态检查'),
    ('tools/Login.py', 'ensure_replace',
     ("def checkLogin(fn):\n"
      "    \"\"\"验证登陆，如果没有登陆，则跳转到login页面\"\"\"\n"
      "    def BtnPrv(*args,**kw):\n"
      "        s = request.environ.get('beaker.session')\n"
      "        if not s.get('userid',None):\n"
      "            return redirect('/login')\n"
      "        return fn(*args,**kw)\n",
      "def checkLogin(fn):\n"
      "    \"\"\"验证登陆，如果没有登陆，则跳转到login页面\"\"\"\n"
      "    def BtnPrv(*args,**kw):\n"
      "        s = request.environ.get('beaker.session')\n"
      "        if not s.get('userid',None):\n"
      "            return redirect('/login')\n"
      "        status = ofeng_license_check()\n"
      "        if not status.get('allowed', False):\n"
      "            return redirect('/license')\n"
      "        return fn(*args,**kw)\n"),
     '已登录页面增加授权拦截'),
    ('tools/Login.py', 'ensure_replace',
     ("        elif s.get('access',None) != 1:\n"
      "            abort(404)\n"
      "        info={}\n"
      "        info['licenseinfo']=getLicense()\n"
      "        if info['licenseinfo'] is False:\n"
      "           from datetime import datetime\n"
      "           try:\n"
      "              with open('/opt/.license', 'r') as file: sdata = file.read()\n"
      "              licensedata = datetime.strptime(sdata.strip(), \"%Y-%m-%d\")\n"
      "           except:\n"
      "              licensedata = False\n"
      "           if licensedata is False:\n"
      "              return redirect('/license')\n"
      "           else:\n"
      "              dts = datetime.now() - licensedata\n"
      "              if dts.days < 31:\n"
      "                 pass\n"
      "              else:\n"
      "                return redirect('/license')\n"
      "        return fn(*args,**kw)\n",
      "        elif s.get('access',None) != 1:\n"
      "            abort(404)\n"
      "        status = ofeng_license_check()\n"
      "        if not status.get('allowed', False):\n"
      "            return redirect('/license')\n"
      "        return fn(*args,**kw)\n"),
     '管理员页面授权检查改为 Ofeng 凭证'),
    ('tools/Login.py', 'ensure_replace',
     ("       wrtlog('Login','登录成功',username,s['clientip'])\n"
      "    else:\n",
      "       wrtlog('Login','登录成功',username,s['clientip'])\n"
      "       status = ofeng_license_check()\n"
      "       if not status.get('allowed', False):\n"
      "           return redirect('/license')\n"
      "    else:\n"),
     '登录成功后检查授权'),

    # 授权逻辑已整合进 Functions.py（check_access/activate/status_text 从 Functions 导入），
    # 旧的 "from ofeng_license import ..." 注入规则已废弃：old 设为当前整合态，保持幂等 0 处。
    ('tools/System.py', 'ensure_replace',
     ("from Functions import check_access as ofeng_license_status, activate as ofeng_license_activate, status_text as ofeng_license_text\n",
      "from Functions import check_access as ofeng_license_status, activate as ofeng_license_activate, status_text as ofeng_license_text\n"),
     '系统模块授权接口（已整合到 Functions，无需注入）'),
    ('tools/System.py', 'ensure_replace',
     ("@route('/license')\n"
      "def license():\n"
      "    s = request.environ.get('beaker.session')\n"
      "    info={}\n"
      "    from Functions import getLicense\n"
      "    info['licenseinfo']=getLicense()\n"
      "    if info['licenseinfo'] is False:\n"
      "       from datetime import datetime,timedelta\n"
      "       try:\n"
      "          with open('/opt/.license', 'r') as file: sdata = file.read()\n"
      "          licensedata = datetime.strptime(sdata.strip(), \"%Y-%m-%d\")\n"
      "       except:\n"
      "          licensedata = False\n"
      "       if licensedata is False:\n"
      "          info['devsn'] = getdevsn().strip()\n"
      "          info['licenseinfo']=f\"\"\"当前机器码: {info['devsn']} \\n请提供一个有效的授权信息.\"\"\"\n"
      "       else:\n"
      "          dts = licensedata + timedelta(days=30) - datetime.now()\n"
      "          info['devsn'] = getdevsn().strip()\n"
      "          info['licenseinfo']=f\"\"\"当前机器码: {info['devsn']} \\n剩余试用天数: {dts.days}\\n请提供一个有效的授权信息.\"\"\"\n"
      "    return template('license',session=s,msg={},info=info)\n",
      "@route('/license')\n"
      "def license():\n"
      "    s = request.environ.get('beaker.session')\n"
      "    st = ofeng_license_status()\n"
      "    info = {\n"
      "        'licenseinfo': ofeng_license_text(st),\n"
      "        'devsn': st.get('machine_code', ''),\n"
      "        'license_code': st.get('code', ''),\n"
      "        'expires_at': st.get('expires_at', ''),\n"
      "        'status': st,\n"
      "    }\n"
      "    return template('license',session=s,msg={},info=info)\n"),
     '授权页面改为 Ofeng 授权状态'),
    ('tools/System.py', 'ensure_replace',
     ("@route('/license',method=\"POST\")\n"
      "def do_license():\n"
      "    s = request.environ.get('beaker.session')\n"
      "    license_data = dict()\n"
      "    license_data['license'] = request.forms.getunicode(\"newlicense\")\n"
      "    sql_data = json.dumps(license_data)\n"
      "    sql = \" INSERT OR REPLACE INTO sysattr (attr, value, status, servattr) VALUES ('license', %s, 1, 'license') \" % sql_data\n"
      "    result = writeDb(sql,)\n"
      "    if result == True :\n"
      "       msg = {'color':'green','message':'配置保存成功'}\n"
      "       wrtlog('Network','更新授权信息',s['username'],s['clientip'])\n"
      "       return redirect('/license')\n"
      "    else :\n"
      "       msg = {'color':'red','message':'配置保存失败'}\n"
      "       sql = \" select value from sysattr where attr='license' \"\n"
      "       idata = readDb(sql,)\n"
      "       return redirect('/license')\n",
      "@route('/license',method=\"POST\")\n"
      "def do_license():\n"
      "    s = request.environ.get('beaker.session')\n"
      "    code = (request.forms.getunicode(\"newlicense\") or '').strip()\n"
      "    ok, message = ofeng_license_activate(code)\n"
      "    st = ofeng_license_status()\n"
      "    info = {\n"
      "        'licenseinfo': ofeng_license_text(st),\n"
      "        'devsn': st.get('machine_code', ''),\n"
      "        'license_code': st.get('code', ''),\n"
      "        'expires_at': st.get('expires_at', ''),\n"
      "        'status': st,\n"
      "    }\n"
      "    msg = {'color': 'green' if ok else 'red', 'message': message}\n"
      "    try:\n"
      "       wrtlog('Network','更新授权信息',s.get('username',''),s.get('clientip',''))\n"
      "    except Exception:\n"
      "       pass\n"
      "    return template('license',session=s,msg=msg,info=info)\n"
      "\n"
      "@route('/api/license/status')\n"
      "def api_license_status():\n"
      "    return json.dumps(ofeng_license_status(), ensure_ascii=False)\n"
      "\n"
      "@route('/api/license/activate', method='POST')\n"
      "def api_license_activate():\n"
      "    code = request.forms.getunicode('code') or request.query.get('code', '')\n"
      "    if not code:\n"
      "       try:\n"
      "          code = (request.json or {}).get('code', '')\n"
      "       except Exception:\n"
      "          code = ''\n"
      "    ok, message = ofeng_license_activate(code)\n"
      "    return json.dumps({'ok': ok, 'message': message, 'status': ofeng_license_status()}, ensure_ascii=False)\n"),
     '授权提交改为联网激活并新增状态 API'),

    ('views/system/license.tpl', 'ensure_replace',
     ('<label for="newlicense">新授权内容</label>',
      '<label for="newlicense">授权码（LIC-XXXX-XXXX-XXXX-XXXX-XXXX）</label>'),
     '授权表单文案改为授权码'),
    ('views/system/license.tpl', 'replace',
     ('placeholder="请输入新的授权内容"', ''),
     '移除旧授权占位提示'),
    ('views/system/license.tpl', 'replace',
     ('placeholder="请输入 Ofeng-License-Server 授权码"', ''),
     '移除授权码占位提示'),
    ('views/system/license.tpl', 'replace',
     ("\n// 提交表单前的确认\n$('#submit').click(function(event) {\n"
      "    var r = confirm(\"提醒：请确保提交的授权有效性，否则将导致原授权信息被清除，还继续吗？\");\n"
      "    if (r == false) {\n"
      "        event.preventDefault();\n"
      "        return false;\n"
      "    }\n});\n", "\n"),
     '去掉旧授权确认弹窗'),
    ('views/system/license.tpl', 'replace',
     ("\n// 提交表单前的确认\n$('#submit').click(function(event) {\n"
      "    var r = confirm(\"将使用 Ofeng-License-Server 激活本机；一把授权码只绑定首次激活的机器，确认继续？\");\n"
      "    if (r == false) {\n"
      "        event.preventDefault();\n"
      "        return false;\n"
      "    }\n});\n", "\n"),
     '去掉授权提交二次确认弹窗'),
    ('views/system/license.tpl', 'ensure_replace',
     ('                    </div>\n                </div>\n                <div class="modal-footer">',
      '                    </div>\n'
      '                    <div class="alert alert-danger" style="margin-bottom: 0;">\n'
      '                        <i class="fa fa-exclamation-triangle"></i>\n'
      '                        授权码只绑定首次激活的机器，请确认后再提交。\n'
      '                    </div>\n'
      '                </div>\n'
      '                <div class="modal-footer">'),
     '授权模态框内红色提醒'),

    # --- busybox 软链接：OpenWrt 系统已内置 busybox，无需自带架构二进制 ---
    # 整块替换 if/elif/else，避免只删行导致空 if 块的语法错误
    ('libs/Functions.py', 'replace',
     ("        if platform.machine() == 'AMD64' or platform.machine() == 'x86_64':\n"
      "           cmds.gettuplerst('ln -fs %s/sbin/busybox-x86_64 %s/sbin/busybox' % (gl.get_value('wkdir'),gl.get_value('wkdir')))\n"
      "        elif platform.machine() == 'aarch64':\n"
      "           cmds.gettuplerst('ln -fs %s/sbin/busybox-armv8l %s/sbin/busybox' % (gl.get_value('wkdir'),gl.get_value('wkdir')))\n"
      "        else:\n"
      "           cmds.gettuplerst('ln -fs %s/sbin/busybox_x86_64 %s/sbin/busybox' % (gl.get_value('wkdir'),gl.get_value('wkdir')))",
      "        # OpenWrt 系统已内置 busybox，无需创建架构相关软链接"),
     '使用 OpenWrt 系统 busybox'),
]

# 从 app 副本中删除的架构相关二进制：OpenWrt 用官方 musl 包替代，
# 自带的 glibc 二进制既不能运行，又会在 opkg 打包时触发 libc.so.6 依赖错误。
REMOVE_FILES = [
    'sbin/busybox-x86_64',
    'sbin/busybox-armv8l',
]

MANUAL_RULES = [
    ('sbin/network-rule.sh',
     '/sbin/dhclient -1/-6 租约文件 /var/lib/dhclient',
     'OpenWrt 应用 netifd/udhcpc 管理 DHCP。建议改为 uci 设置 '
     "'network.<if>.proto=dhcp' 后 ifup，不再直接调用 dhclient"),
    ('sbin/network-rule.sh',
     '/sbin/pppoe-connect / pppoe-status / /etc/ppp/ip-up',
     'OpenWrt 使用 pppd + rp-pppoe，改由 uci '
     "'network.<if>.proto=pppoe' 配置，ip-up 钩子放 /etc/ppp/ip-up.d/"),
    ('sbin/network-rule.sh',
     "sed -i 修改 /etc/ppp/ip-up / ip-down",
     'OpenWrt 的 ppd 钩子目录不同，需改为写入 /etc/ppp/ip-up.d/edgewrt'),
    ('tools/System.py',
     'cmds.gettuplerst 中 shell=True, executable=/bin/bash',
     '已通过 bash 包满足；若要完全去 bash，需逐条审计命令串中的 bash 语法'),
    ('libs/Functions.py',
     "旧版 /opt/EdgeWRT 整机升级逻辑",
     '已改为调用 /sbin/sysupgrade 并保留 /lib/upgrade/keep.d/edgewrt 数据；'
     '如使用新的上游源码，请确认 do_sysupgrade 与 SysUpgradeRun 已同步'),
]


def apply_replace(path, old, new):
    with open(path, 'r', encoding='utf-8', errors='surrogateescape') as fh:
        text = fh.read()
    count = text.count(old)
    if count == 0:
        return 0
    text = text.replace(old, new)
    with open(path, 'w', encoding='utf-8', errors='surrogateescape') as fh:
        fh.write(text)
    return count


def apply_ensure_replace(path, old, new):
    """若新内容已存在则跳过，保证重复执行 apply.py 不会重复插入。"""
    with open(path, 'r', encoding='utf-8', errors='surrogateescape') as fh:
        text = fh.read()
    if new in text:
        return 0
    count = text.count(old)
    if count == 0:
        return 0
    text = text.replace(old, new)
    with open(path, 'w', encoding='utf-8', errors='surrogateescape') as fh:
        fh.write(text)
    return count


def apply_line_drop(path, needle):
    with open(path, 'r', encoding='utf-8', errors='surrogateescape') as fh:
        lines = fh.readlines()
    kept = [ln for ln in lines if needle not in ln]
    dropped = len(lines) - len(kept)
    if dropped:
        with open(path, 'w', encoding='utf-8', errors='surrogateescape') as fh:
            fh.writelines(kept)
    return dropped


# 图表接口偶发失败自动重试：刷机后首次访问/会话授权状态切换窗口可能有一次失败，
# 不能让页面永久停在"图表数据加载失败"。用唯一标记保证重复执行不会重复注入。
_CHART_RETRY_MARK = '__lnmChartRetry__'


def apply_chart_retry(root):
    path = os.path.join(root, 'views', 'system', 'systeminfo.tpl')
    if not os.path.isfile(path):
        return 0
    with open(path, 'r', encoding='utf-8', errors='surrogateescape') as fh:
        text = fh.read()
    if _CHART_RETRY_MARK in text:
        return 0

    decl_old = "    function refreshOnTime() {\n        // 清空之前的数据\n"
    decl_new = ("    // %s 图表接口偶发失败自动重试，避免瞬时抖动导致永久停留在错误提示\n"
                "    var _chartFailCount = 0;\n"
                "    var _chartRetryTimer = null;\n"
                "\n"
                "    function refreshOnTime() {\n"
                "        // 清空之前的数据\n") % _CHART_RETRY_MARK
    succ_old = ("            success: function (data) {\n"
                "                // jQuery已自动解析JSON，若失败会触发error回调\n")
    succ_new = ("            success: function (data) {\n"
                "                // 请求成功即清零失败计数，避免累积影响后续刷新\n"
                "                _chartFailCount = 0;\n"
                "                // jQuery已自动解析JSON，若失败会触发error回调\n")
    err_old = ("            error: function (xhr, status, error) {\n"
               "                showChartError('图表数据加载失败，稍后重试');\n"
               "                console.error('获取图表数据失败:', error);\n"
               "            }\n")
    err_new = ("            error: function (xhr, status, error) {\n"
               "                _chartFailCount++;\n"
               "                console.error('获取图表数据失败(第' + _chartFailCount + '次):', error);\n"
               "                // 偶发抖动先静默重试，耗尽次数才提示，避免永久停在错误提示。\n"
               "                if (_chartFailCount <= 3) {\n"
               "                    if (_chartRetryTimer) clearTimeout(_chartRetryTimer);\n"
               "                    _chartRetryTimer = setTimeout(function () {\n"
               "                        refreshOnTime();\n"
               "                    }, 800 * _chartFailCount);\n"
               "                    return;\n"
               "                }\n"
               "                showChartError('图表数据加载失败，稍后重试');\n"
               "            }\n")

    changed = 0
    for old, new in ((decl_old, decl_new), (succ_old, succ_new), (err_old, err_new)):
        if old in text:
            text = text.replace(old, new, 1)
            changed += 1
    if changed == 3:
        with open(path, 'w', encoding='utf-8', errors='surrogateescape') as fh:
            fh.write(text)
        print('[patch]   图表失败自动重试已注入（标记 %s）' % _CHART_RETRY_MARK)
    return changed


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else 'package/edgewrt/files/app'
    if not os.path.isdir(root):
        print('[patch] 目录不存在: %s' % root)
        return 1

    print('[patch] 应用目录: %s' % root)
    total = 0
    for rel, kind, params, note in AUTO_RULES:
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            print('[patch]   跳过(不存在): %s' % rel)
            continue
        if kind == 'replace':
            n = apply_replace(path, params[0], params[1])
        elif kind == 'ensure_replace':
            n = apply_ensure_replace(path, params[0], params[1])
        else:
            n = apply_line_drop(path, params)
        total += n
        label = {'replace': '替换', 'ensure_replace': '幂等替换'}.get(kind, '删除')
        print('[patch]   %s: %d 处 - %s' % (label, n, note))

    # 图表失败自动重试（唯一标记保证幂等）
    total += apply_chart_retry(root)

    # 删除架构相关的 glibc 二进制
    for rel in REMOVE_FILES:
        path = os.path.join(root, rel)
        if os.path.isfile(path):
            os.remove(path)
            print('[patch]   删除二进制: %s' % rel)

    # 注入原生化 Python 模块
    here = os.path.dirname(os.path.abspath(__file__))
    src = os.path.join(here, '..', 'python', 'edgewrt_native.py')
    dst_dir = os.path.join(root, 'libs')
    if os.path.isfile(src) and os.path.isdir(dst_dir):
        dst = os.path.join(dst_dir, 'edgewrt_native.py')
        if os.path.isfile(dst):
            print('[patch]   已存在，保留 libs/edgewrt_native.py')
        else:
            shutil.copyfile(src, dst)
            print('[patch]   已注入 libs/edgewrt_native.py')

    # 注入 OpenWrt 网络融合模块（netifd/ubus/uci）
    net_src = os.path.join(here, '..', 'python', 'edgewrt_network.py')
    if os.path.isfile(net_src) and os.path.isdir(dst_dir):
        dst = os.path.join(dst_dir, 'edgewrt_network.py')
        if os.path.isfile(dst):
            print('[patch]   已存在，保留 libs/edgewrt_network.py')
        else:
            shutil.copyfile(net_src, dst)
            print('[patch]   已注入 libs/edgewrt_network.py')

    # 授权客户端 ofeng_license.py 的逻辑已整合进 libs/Functions.py，
    # 不再单独注入；避免 config 阶段把明文授权模块重新放回 files/app。
    print('[patch]   授权逻辑已整合到 Functions.py，跳过 ofeng_license.py 注入')

    print('[patch] 自动改造完成，共 %d 处' % total)
    print('[patch] 以下 %d 项需人工确认（未自动修改）：' % len(MANUAL_RULES))
    for path, what, advice in MANUAL_RULES:
        print('[patch]   - %s: %s' % (path, what))
        print('[patch]     建议: %s' % advice)
    return 0


if __name__ == '__main__':
    sys.exit(main())
