(function () {
  "use strict";

  let apiLoaded = false;
  let currentRole = "support";
  let currentUser = "";
  const originalSwitchPage = switchPage;

  async function api(path, method, body) {
    const options = {
      method: method || "GET",
      credentials: "same-origin",
      headers: { "Accept": "application/json" }
    };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    const response = await fetch(path, options);
    let data = {};
    try { data = await response.json(); } catch (_) {}
    if (!response.ok) {
      throw new Error(data.detail || data.message || ("HTTP " + response.status));
    }
    return data;
  }

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch];
    });
  }

  function notify(message, type) {
    if (typeof showToast === "function") showToast(message, type || "success");
  }

  function saveDB() {
    if (typeof updateAlertBadge === "function") updateAlertBadge();
  }

  async function loadServerData() {
    const results = await Promise.all([
      api("/api/dashboard-data"),
      api("/api/me"),
      api("/api/settings")
    ]);
    const data = results[0];
    currentRole = results[1].role || "support";
    currentUser = results[1].username || "";
    db.packages = (data.plans || []).map(function (p) {
      return Object.assign({}, p, {
        id: Number(p.id),
        duration: Number(p.duration || p.validity_days || 30),
        dataLimit: p.dataLimit || p.data_limit || "غير محدود"
      });
    });
    db.subscribers = (data.subscribers || []).map(function (s) {
      return Object.assign({}, s, {
        id: Number(s.id),
        packageId: Number(s.packageId || s.plan_id || 0),
        routerId: Number(s.routerId || s.router_id || 0),
        fullName: s.fullName || s.full_name || "",
        type: s.type || (s.service_type === "hotspot" ? "Hotspot" : "PPPoE"),
        endDate: s.endDate || s.expires_at || "",
        startDate: s.startDate || "",
        password: "",
        online: !!s.online
      });
    });
    db.routers = (data.routers || []).map(function (r) {
      return Object.assign({}, r, {
        id: Number(r.id),
        name: r.name || r.shortname || "MikroTik",
        ip: r.ip || r.nasname || "",
        model: r.model || "MikroTik",
        version: r.version || "—",
        status: r.status === "online" ? "online" : "offline",
        cpu: r.cpu == null ? 0 : r.cpu,
        ram: r.ram == null ? 0 : r.ram,
        uptime: r.uptime || "—",
        apiUser: r.apiUser || r.api_username || ""
      });
    });
    db.invoices = (data.invoices || []).map(function (i) {
      return Object.assign({}, i, {
        id: Number(i.id),
        subscriberId: Number(i.subscriberId || i.subscriber_id),
        date: i.date || "",
        amount: Number(i.amount || 0),
        paid: Number(i.paid || 0)
      });
    });
    db.users = (data.users || []).map(function (u) {
      return Object.assign({}, u, {
        id: Number(u.id),
        lastLogin: u.lastLogin || u.last_login || "—"
      });
    });
    db.settings = Object.assign({}, db.settings, results[2] || {});
    apiLoaded = true;
    applyAccessRules();
    if (currentPage === "routers" && (currentRole === "admin" || currentRole === "support")) {
      await refreshRouterData(false);
    }
    saveDB();
    originalSwitchPage(currentPage || "dashboard");
    if ((currentPage || "dashboard") === "dashboard") mountDashboardUpdateNotice();
  }

  function applyAccessRules() {
    const hiddenPages = [];
    if (currentRole !== "admin") hiddenPages.push("users", "settings");
    if (currentRole === "support") hiddenPages.push("invoices");
    if (currentRole === "accountant") hiddenPages.push("routers");
    document.querySelectorAll(".nav-btn[data-page]").forEach(function (button) {
      const page = button.dataset.page;
      button.classList.toggle("hidden", hiddenPages.indexOf(page) >= 0);
    });
  }

  function applyPagePermissions(page) {
    const rules = [
      ["openPackageModal", currentRole === "admin"],
      ["openRouterModal", currentRole === "admin"],
      ["rebootRouter", currentRole === "admin"],
      ["deleteSubscriber", currentRole === "admin"],
      ["renewSubscriber", currentRole === "admin" || currentRole === "sales"],
      ["openSubscriberModal", currentRole === "admin" || currentRole === "sales"],
      ["toggleSubscriberStatus", currentRole === "admin" || currentRole === "support"],
      ["toggleConnection", currentRole === "admin" || currentRole === "support"],
      ["syncRouter", currentRole === "admin" || currentRole === "support"],
      ["openInvoiceModal", ["admin", "sales", "accountant"].indexOf(currentRole) >= 0],
      ["payFullInvoice", currentRole === "admin" || currentRole === "accountant"]
    ];
    document.querySelectorAll("#mainContent [onclick]").forEach(function (element) {
      const action = element.getAttribute("onclick") || "";
      rules.forEach(function (rule) {
        if (action.indexOf(rule[0] + "(") === 0) element.classList.toggle("hidden", !rule[1]);
      });
    });
  }

  async function refreshAll(targetPage) {
    try {
      await loadServerData();
      if (targetPage) originalSwitchPage(targetPage);
    } catch (error) {
      notify("تعذر تحديث البيانات: " + error.message, "error");
    }
  }

  async function refreshRouterData(redraw) {
    if (currentRole !== "admin" && currentRole !== "support") return;
    try {
      const result = await api("/api/routers/live");
      (result.routers || []).forEach(function (live) {
        const router = db.routers.find(function (item) { return Number(item.id) === Number(live.id); });
        if (!router) return;
        router.status = live.status === "online" ? "online" : "offline";
        router.model = live.model || live.identity || router.model;
        router.version = live.version || router.version;
        router.uptime = live.uptime || router.uptime;
        router.cpu = live.cpu == null ? 0 : live.cpu;
        router.ram = live.ram == null ? 0 : live.ram;
        router.pppoe_active = live.pppoe_active || 0;
        router.hotspot_active = live.hotspot_active || 0;
      });
      if (redraw !== false && currentPage === "routers") originalSwitchPage("routers");
    } catch (error) {
      console.warn("Router status refresh unavailable:", error.message);
    }
  }

  switchPage = function (page) {
    if (!apiLoaded) return;
    if ((page === "users" || page === "settings") && currentRole !== "admin") page = "dashboard";
    originalSwitchPage(page);
    applyPagePermissions(page);
    if (page === "routers") refreshRouterData(false);
    if (page === "settings") {
      const currency = document.querySelector('#mainContent [name="currency"]');
      if (currency) currency.value = db.settings.currency || "IQD";
      ["authPort", "acctPort", "coaPort"].forEach(function (name) {
        const field = document.querySelector('#mainContent [name="' + name + '"]');
        if (field) {
          field.readOnly = true;
          field.title = "يتم التحكم بهذا المنفذ من إعدادات خدمة FreeRADIUS على السيرفر";
        }
      });
    }
    if (page === "settings") mountUpdatePanel();
    if (page === "dashboard") mountDashboardUpdateNotice();
  };

  window.switchPage = switchPage;
  window.saveDB = saveDB;
  window.refreshRMPData = function () { return refreshAll(currentPage); };

  const originalOpenSubscriberModal = window.openSubscriberModal;
  if (typeof originalOpenSubscriberModal === "function") {
    window.openSubscriberModal = function (id) {
      originalOpenSubscriberModal(id);
      if (id) {
        const password = document.querySelector('#modalBody input[name="password"]');
        if (password) {
          password.value = "";
          password.required = false;
          password.placeholder = "اتركه فارغاً للإبقاء على كلمة المرور الحالية";
        }
      }
    };
  }

  const originalOpenRouterModal = window.openRouterModal;
  if (typeof originalOpenRouterModal === "function") {
    window.openRouterModal = function () {
      originalOpenRouterModal();
      const port = document.querySelector('#modalBody input[name="sslPort"]');
      if (port) {
        port.value = "443";
        const label = port.parentElement && port.parentElement.querySelector("label");
        if (label) label.textContent = "REST HTTPS Port";
      }
      const apiUser = document.querySelector('#modalBody input[name="apiUser"]');
      if (apiUser && apiUser.parentElement && !document.querySelector('#modalBody input[name="apiPassword"]')) {
        const wrapper = document.createElement("div");
        wrapper.innerHTML = '<label class="block text-xs font-bold mb-1">كلمة مرور RouterOS API *</label><input name="apiPassword" type="password" required autocomplete="new-password" class="w-full px-3 py-2 rounded-xl bg-slate-100 dark:bg-dark-bg border border-slate-200 dark:border-dark-border font-mono">';
        apiUser.parentElement.insertAdjacentElement("afterend", wrapper);
      }
    };
  }

  saveSubscriber = async function (event, id) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.target).entries());
    const payload = {
      username: values.username,
      password: values.password || "",
      full_name: values.fullName,
      phone: values.phone || "",
      type: values.type,
      plan_id: Number(values.packageId),
      router_id: values.routerId ? Number(values.routerId) : null,
      ip: values.ip || "",
      mac: values.mac || "",
      status: values.status || "active",
      endDate: values.endDate
    };
    try {
      if (id) await api("/api/subscribers/" + Number(id), "PUT", payload);
      else await api("/api/subscribers", "POST", payload);
      closeModal();
      await refreshAll("subscribers");
      notify(id ? "تم تحديث المشترك في قاعدة البيانات" : "تم إنشاء المشترك وربطه بـ FreeRADIUS");
    } catch (error) {
      notify("تعذر حفظ المشترك: " + error.message, "error");
    }
  };

  toggleSubscriberStatus = async function (id) {
    try {
      const result = await api("/api/subscribers/" + Number(id) + "/toggle", "POST", {});
      await refreshAll(currentPage);
      notify(result.enabled ? "تم تفعيل الحساب" : "تم إيقاف الحساب وفصل الجلسات النشطة", result.enabled ? "success" : "warning");
    } catch (error) {
      notify("تعذر تغيير حالة المشترك: " + error.message, "error");
    }
  };

  toggleConnection = async function (id) {
    const subscriber = db.subscribers.find(function (item) { return Number(item.id) === Number(id); });
    if (!subscriber) return;
    if (!subscriber.online) {
      notify("المشترك غير متصل حالياً؛ يبدأ الاتصال من جهازه بعد تفعيل الحساب", "info");
      return;
    }
    try {
      const result = await api("/api/subscribers/" + Number(id) + "/disconnect", "POST", {});
      await refreshAll(currentPage);
      notify(result.disconnected ? "تم إرسال أمر الفصل إلى MikroTik" : "لم يتم العثور على جلسة نشطة لهذا المشترك", result.disconnected ? "warning" : "info");
    } catch (error) {
      notify("تعذر فصل الاتصال: " + error.message, "error");
    }
  };

  renewSubscriber = async function (id) {
    try {
      const result = await api("/api/subscribers/" + Number(id) + "/renew", "POST", {});
      await refreshAll(currentPage);
      notify(result.invoice_id ? "تم التجديد وإنشاء فاتورة غير مدفوعة بقيمة " + formatIQD(result.invoice_amount) : "تم تجديد الاشتراك", "success");
    } catch (error) {
      notify("تعذر تجديد الاشتراك: " + error.message, "error");
    }
  };

  deleteSubscriber = async function (id) {
    if (!confirm("هل تريد حذف سجل المشترك نهائياً؟ إذا كانت له فواتير محفوظة يجب إيقافه بدلاً من حذفه.")) return;
    try {
      await api("/api/subscribers/" + Number(id), "DELETE");
      await refreshAll(currentPage);
      notify("تم حذف المشترك من قاعدة البيانات");
    } catch (error) {
      notify("تعذر الحذف: " + error.message, "error");
    }
  };

  savePackage = async function (event, id) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.target).entries());
    const payload = {
      name: values.name,
      download: values.download,
      upload: values.upload,
      rate_limit: String(values.download) + "/" + String(values.upload),
      duration: Number(values.duration),
      price: Number(values.price),
      dataLimit: values.dataLimit || "غير محدود",
      devices: Number(values.devices || 1)
    };
    try {
      if (id) await api("/api/plans/" + Number(id), "PUT", payload);
      else await api("/api/plans", "POST", payload);
      closeModal();
      await refreshAll("packages");
      notify(id ? "تم تحديث الباقة وتطبيق السرعة على مجموعة RADIUS" : "تم إنشاء الباقة في قاعدة البيانات");
    } catch (error) {
      notify("تعذر حفظ الباقة: " + error.message, "error");
    }
  };

  saveRouter = async function (event) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.target).entries());
    let created = null;
    try {
      created = await api("/api/routers", "POST", {
        name: values.name,
        ip: values.ip,
        radius_secret: values.secret,
        type: "other"
      });
      await api("/api/routers/" + created.id + "/credentials", "PUT", {
        rest_url: "https://" + values.ip + ":" + Number(values.sslPort || 443),
        api_username: values.apiUser,
        api_password: values.apiPassword
      });
      closeModal();
      await refreshAll("routers");
      notify("تم تسجيل NAS وحفظ بيانات RouterOS REST المشفرة. تأكد من تطابق RADIUS Secret داخل الراوتر.");
    } catch (error) {
      await refreshAll("routers");
      notify(created ? "تم تسجيل NAS لكن تعذر حفظ اتصال REST: " + error.message : "تعذر إضافة الراوتر: " + error.message, "error");
    }
  };

  syncRouter = async function (id) {
    try {
      const snapshot = await api("/api/routers/" + Number(id) + "/sync", "POST", {});
      const router = db.routers.find(function (item) { return Number(item.id) === Number(id); });
      if (router) {
        router.status = "online";
        router.model = snapshot.model || snapshot.identity || router.model;
        router.version = snapshot.version || router.version;
        router.uptime = snapshot.uptime || router.uptime;
        router.cpu = snapshot.cpu_load == null ? 0 : snapshot.cpu_load;
        router.ram = snapshot.ram_used == null ? 0 : snapshot.ram_used;
      }
      originalSwitchPage("routers");
      notify("تمت مزامنة بيانات الراوتر مباشرة");
    } catch (error) {
      notify("فشلت مزامنة الراوتر: " + error.message, "error");
    }
  };

  rebootRouter = async function (id) {
    const router = db.routers.find(function (item) { return Number(item.id) === Number(id); });
    if (!router || !confirm("سيتم إعادة تشغيل " + router.name + " وقد تنقطع خدمة المشتركين مؤقتاً. هل تتابع؟")) return;
    try {
      await api("/api/routers/" + Number(id) + "/reboot", "POST", {});
      notify("تم إرسال أمر إعادة التشغيل إلى الراوتر", "warning");
      setTimeout(function () { refreshRouterData(true); }, 8000);
    } catch (error) {
      notify("تعذر إعادة تشغيل الراوتر: " + error.message, "error");
    }
  };

  saveInvoice = async function (event) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.target).entries());
    try {
      await api("/api/invoices", "POST", {
        subscriberId: Number(values.subscriberId),
        amount: Number(values.amount),
        paid: Number(values.paid),
        method: values.method
      });
      closeModal();
      await refreshAll("invoices");
      notify("تم حفظ الفاتورة والدفعة في MariaDB");
    } catch (error) {
      notify("تعذر إنشاء الفاتورة: " + error.message, "error");
    }
  };

  payFullInvoice = async function (id) {
    try {
      await api("/api/invoices/" + Number(id) + "/payments", "POST", {});
      await refreshAll("invoices");
      notify("تم تسديد الرصيد المتبقي للفاتورة #" + id);
    } catch (error) {
      notify("تعذر تسجيل التسديد: " + error.message, "error");
    }
  };

  saveSettings = async function (event) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.target).entries());
    try {
      await api("/api/settings", "PUT", {
        radiusServer: values.radiusServer || "",
        currency: values.currency || "IQD",
        language: values.language || "ar",
        apiTimeout: Number(values.apiTimeout || 5)
      });
      await refreshAll("settings");
      notify("تم حفظ العنوان والعملة والمهلة. منافذ FreeRADIUS تُدار من إعدادات السيرفر.");
    } catch (error) {
      notify("تعذر حفظ الإعدادات: " + error.message, "error");
    }
  };

  resetDemoData = function () {
    notify("هذه قاعدة بيانات تشغيلية؛ لا يمكن استبدال بياناتها ببيانات تجريبية من هذه الصفحة", "error");
  };

  renderUsers = function () {
    if (currentRole !== "admin") return '<div class="p-6 text-sm text-slate-400">لا تملك صلاحية إدارة المستخدمين.</div>';
    const rows = db.users.map(function (user) {
      return '<tr class="border-b border-slate-100 dark:border-dark-border">' +
        '<td class="p-4 font-bold">' + esc(user.name) + '</td>' +
        '<td class="p-4 font-mono text-indigo-500">' + esc(user.username) + '</td>' +
        '<td class="p-4">' + esc(user.role) + '</td>' +
        '<td class="p-4 font-mono text-xs text-slate-400">' + esc(user.lastLogin || "—") + '</td>' +
        '<td class="p-4">' + (user.enabled === false ? "موقوف" : "نشط") + '</td>' +
        '<td class="p-4 whitespace-nowrap">' +
        (Number(user.id) === 0 ? "حساب أساسي" :
          '<button class="text-indigo-500 font-bold ml-2" onclick="openUserModal(' + Number(user.id) + ')">تعديل</button>' +
          '<button class="text-amber-500 font-bold ml-2" onclick="toggleUserStatus(' + Number(user.id) + ')">' + (user.enabled === false ? "تفعيل" : "إيقاف") + '</button>' +
          '<button class="text-rose-500 font-bold" onclick="deleteUser(' + Number(user.id) + ')">حذف</button>') +
        '</td></tr>';
    }).join("");
    return '<div class="bg-white dark:bg-dark-card border border-slate-200 dark:border-dark-border rounded-2xl overflow-hidden shadow-sm">' +
      '<div class="p-5 border-b border-slate-200 dark:border-dark-border flex items-center justify-between"><div><h3 class="font-bold text-base">المستخدمين والصلاحيات</h3><p class="text-xs text-slate-400">حسابات تشغيلية بصلاحيات منفصلة</p></div>' +
      '<button onclick="openUserModal()" class="px-4 py-2 rounded-xl bg-indigo-600 text-white text-sm font-bold">إضافة مستخدم</button></div>' +
      '<div class="overflow-x-auto"><table class="w-full text-sm text-right"><thead class="bg-slate-50 dark:bg-dark-bg/50 text-xs text-slate-400"><tr><th class="p-4">الاسم</th><th class="p-4">اسم المستخدم</th><th class="p-4">الصلاحية</th><th class="p-4">آخر دخول</th><th class="p-4">الحالة</th><th class="p-4">إجراءات</th></tr></thead><tbody>' +
      (rows || '<tr><td colspan="6" class="p-5 text-center text-slate-400">لا توجد حسابات إضافية</td></tr>') +
      '</tbody></table></div></div>';
  };

  window.openUserModal = function (id) {
    if (currentRole !== "admin") return;
    const user = id ? db.users.find(function (item) { return Number(item.id) === Number(id); }) : null;
    if (id && !user) return;
    const roles = [
      ["sales", "موظف مبيعات"],
      ["support", "دعم فني"],
      ["accountant", "محاسب"],
      ["admin", "مدير النظام"]
    ];
    const roleOptions = roles.map(function (item) {
      return '<option value="' + item[0] + '" ' + (user && user.role_key === item[0] ? "selected" : "") + '>' + item[1] + '</option>';
    }).join("");
    const html = '<form onsubmit="saveUser(event,' + (id ? Number(id) : "null") + ')" class="grid grid-cols-1 gap-3 text-sm">' +
      '<label>الاسم الكامل<input name="name" required maxlength="120" value="' + esc(user ? user.name : "") + '" class="w-full mt-1 px-3 py-2 rounded-xl bg-slate-100 dark:bg-dark-bg border border-slate-200 dark:border-dark-border"></label>' +
      '<label>اسم المستخدم<input name="username" ' + (id ? "readonly" : "required") + ' value="' + esc(user ? user.username : "") + '" class="w-full mt-1 px-3 py-2 rounded-xl bg-slate-100 dark:bg-dark-bg border border-slate-200 dark:border-dark-border"></label>' +
      '<label>الصلاحية<select name="role" class="w-full mt-1 px-3 py-2 rounded-xl bg-slate-100 dark:bg-dark-bg border border-slate-200 dark:border-dark-border">' + roleOptions + '</select></label>' +
      '<label>كلمة المرور ' + (id ? "(اختياري للتغيير)" : "(10 أحرف على الأقل)") + '<input name="password" type="password" ' + (id ? "" : "required minlength=\"10\"") + ' autocomplete="new-password" class="w-full mt-1 px-3 py-2 rounded-xl bg-slate-100 dark:bg-dark-bg border border-slate-200 dark:border-dark-border"></label>' +
      '<div class="flex justify-end gap-2 pt-3"><button type="button" onclick="closeModal()" class="px-4 py-2 rounded-xl bg-slate-200 dark:bg-dark-border">إلغاء</button><button class="px-5 py-2 rounded-xl bg-indigo-600 text-white font-bold">حفظ</button></div></form>';
    openModal(id ? "تعديل مستخدم" : "إضافة مستخدم", html);
  };

  window.saveUser = async function (event, id) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.target).entries());
    const payload = { name: values.name, username: values.username, role: values.role, password: values.password || undefined };
    try {
      if (id) {
        const existing = db.users.find(function (user) { return Number(user.id) === Number(id); });
        payload.enabled = existing ? existing.enabled !== false : true;
        delete payload.username;
        await api("/api/users/" + Number(id), "PUT", payload);
      } else {
        await api("/api/users", "POST", payload);
      }
      closeModal();
      await refreshAll("users");
      notify(id ? "تم تحديث صلاحيات المستخدم" : "تم إنشاء حساب المستخدم");
    } catch (error) {
      notify("تعذر حفظ المستخدم: " + error.message, "error");
    }
  };

  window.toggleUserStatus = async function (id) {
    const user = db.users.find(function (item) { return Number(item.id) === Number(id); });
    if (!user || Number(id) === 0) return;
    try {
      await api("/api/users/" + Number(id), "PUT", {
        name: user.name, role: user.role_key, enabled: user.enabled === false
      });
      await refreshAll("users");
      notify("تم تحديث حالة الحساب");
    } catch (error) {
      notify("تعذر تغيير حالة الحساب: " + error.message, "error");
    }
  };

  window.deleteUser = async function (id) {
    if (!confirm("هل تريد حذف حساب المستخدم؟")) return;
    try {
      await api("/api/users/" + Number(id), "DELETE");
      await refreshAll("users");
      notify("تم حذف حساب المستخدم");
    } catch (error) {
      notify("تعذر حذف المستخدم: " + error.message, "error");
    }
  };


  let updatePollTimer = null;
  let updatePollAttempts = 0;

  let latestReleaseInfo = null;

  async function loadAvailableUpdate() {
    try {
      const response = await fetch("/admin/update/available", { credentials: "same-origin", headers: { "Accept": "application/json" } });
      if (!response.ok) return;
      const data = await response.json();
      latestReleaseInfo = data.available ? data : null;
      renderAvailableUpdate();
    } catch (_) {}
  }

  function releaseDetailsHtml() {
    if (!latestReleaseInfo) return "";
    const groups = [
      ["المميزات الجديدة", latestReleaseInfo.features || []],
      ["الإصلاحات", latestReleaseInfo.fixes || []],
      ["تحسينات الأداء والاستقرار", latestReleaseInfo.improvements || []]
    ];
    return groups.map(function (group) {
      if (!group[1].length) return "";
      return '<div class="mt-3"><h4 class="text-xs font-bold text-slate-500 mb-1">' + esc(group[0]) + '</h4><ul class="list-disc pr-5 text-sm space-y-1">' +
        group[1].map(function (item) { return '<li>' + esc(item) + '</li>'; }).join("") + '</ul></div>';
    }).join("");
  }

  function renderAvailableUpdate() {
    const details = releaseDetailsHtml();
    const panel = document.getElementById("rmpUpdateReleaseDetails");
    if (panel) {
      panel.innerHTML = latestReleaseInfo
        ? '<div class="rounded-xl border border-indigo-500/30 bg-indigo-500/5 p-4"><div class="flex items-center justify-between gap-2"><strong class="text-sm">يتوفر تحديث جديد</strong><span class="text-xs font-mono">الإصدار ' + esc(latestReleaseInfo.version) + '</span></div><p class="text-xs text-slate-500 mt-1">' + esc(latestReleaseInfo.title || "تحديث جديد للنظام") + '</p>' + details + '</div>'
        : '<p class="text-xs text-slate-400">لا توجد تحديثات جديدة حالياً.</p>';
    }
    const dashboard = document.getElementById("rmpDashboardUpdateNotice");
    if (dashboard) {
      dashboard.innerHTML = latestReleaseInfo
        ? '<div class="rounded-2xl border border-indigo-500/30 bg-indigo-500/5 p-4 mb-5"><div class="flex items-center gap-2 font-bold text-sm"><span class="text-indigo-500">●</span> تحديث جديد متاح — الإصدار ' + esc(latestReleaseInfo.version) + '</div><p class="text-xs text-slate-500 mt-1">' + esc(latestReleaseInfo.title || "يتوفر تحديث للنظام") + '</p><button type="button" id="rmpDashboardUpdateDetails" class="mt-3 text-xs font-bold text-indigo-500">عرض المميزات والإصلاحات</button></div>'
        : "";
      const open = document.getElementById("rmpDashboardUpdateDetails");
      if (open) open.addEventListener("click", function () { switchPage("settings"); });
    }
  }

  function mountDashboardUpdateNotice() {
    if (currentRole !== "admin" || currentPage !== "dashboard") return;
    const mainContent = document.getElementById("mainContent");
    if (!mainContent || document.getElementById("rmpDashboardUpdateNotice")) return;
    const notice = document.createElement("div");
    notice.id = "rmpDashboardUpdateNotice";
    mainContent.prepend(notice);
    renderAvailableUpdate();
  }

  function mountUpdatePanel() {
    if (currentRole !== "admin") return;
    const mainContent = document.getElementById("mainContent");
    if (!mainContent || document.getElementById("rmpGithubUpdatePanel")) return;
    const settingsForm = mainContent.querySelector('form[onsubmit*="saveSettings"]');
    const panel = document.createElement("section");
    panel.id = "rmpGithubUpdatePanel";
    panel.className = "mt-6 bg-white dark:bg-dark-card border border-slate-200 dark:border-dark-border rounded-2xl p-5 shadow-sm";
    panel.innerHTML =
      '<div id="rmpUpdateReleaseDetails" class="mb-4"></div>' +
      '<div class="flex flex-wrap items-center justify-between gap-3">' +
        '<div><h3 class="font-bold text-base">تحديث النظام</h3>' +
        '<p class="text-xs text-slate-400 mt-1">تنزيل التحديث وتطبيقه على الخادم.</p></div>' +
        '<button id="rmpGithubUpdateButton" type="button" class="px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-bold">تحديث النظام</button>' +
      '</div>' +
      '<p id="rmpGithubUpdateState" class="text-sm mt-4 text-slate-500">حالة التحديث: لم يتم طلب تحديث جديد.</p>' +
      '<div id="rmpGithubProgressWrap" class="hidden mt-4"><div class="flex items-center justify-between gap-3 text-xs mb-2"><span id="rmpGithubUpdateStage">بانتظار بدء التحديث</span><strong id="rmpGithubUpdatePercent">0%</strong></div><div class="h-3 rounded-full bg-slate-200 dark:bg-slate-700 overflow-hidden"><div id="rmpGithubUpdateBar" class="h-full rounded-full bg-indigo-600 transition-all duration-500" style="width:0%"></div></div></div>';
    if (settingsForm && settingsForm.parentNode) {
      settingsForm.insertAdjacentElement("afterend", panel);
    } else {
      mainContent.appendChild(panel);
    }
    document.getElementById("rmpGithubUpdateButton").addEventListener("click", startDashboardUpdate);
    refreshDashboardUpdateStatus(false);
    loadAvailableUpdate();
  }

  function setDashboardUpdateView(data) {
    const state = document.getElementById("rmpGithubUpdateState");
    const button = document.getElementById("rmpGithubUpdateButton");
    const wrap = document.getElementById("rmpGithubProgressWrap");
    const bar = document.getElementById("rmpGithubUpdateBar");
    const percent = document.getElementById("rmpGithubUpdatePercent");
    const stage = document.getElementById("rmpGithubUpdateStage");
    if (!state || !button) return;
    const progress = Math.max(0, Math.min(100, Number(data.percent || 0)));
    if (wrap) wrap.classList.toggle("hidden", data.status === "unknown" && progress === 0);
    if (bar) bar.style.width = progress + "%";
    if (percent) percent.textContent = progress + "%";
    if (stage) stage.textContent = data.stage || "جاري التحديث";
    const labels = {
      running: "التحديث قيد التنفيذ… لا تغلق هذه الصفحة.",
      success: "اكتمل التحديث بنجاح. تم تطبيق الملفات وإعادة تشغيل الخدمات.",
      failed: "تعذر إكمال التحديث. يمكنك إعادة المحاولة.",
      unknown: "حالة التحديث غير معروفة؛ لم يصل تأكيد من خدمة التحديث."
    };
    state.textContent = labels[data.status] || ("حالة التحديث: " + String(data.status || "unknown"));
    state.className = "text-sm mt-4 " + (data.status === "failed" ? "text-rose-500" : data.status === "success" ? "text-emerald-500" : "text-slate-500");
    button.disabled = data.status === "running";
    button.textContent = data.status === "running" ? "التحديث جارٍ…" : "تحديث النظام";
    button.classList.toggle("opacity-60", button.disabled);
    button.classList.toggle("cursor-not-allowed", button.disabled);
  }

  async function refreshDashboardUpdateStatus(continuePolling) {
    try {
      const response = await fetch("/admin/update/status", { credentials: "same-origin", headers: { "Accept": "application/json" } });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "تعذر قراءة حالة التحديث");
      setDashboardUpdateView(data);
      if (continuePolling && (data.status === "running" || data.status === "unknown") && updatePollAttempts < 120) {
        updatePollAttempts += 1;
        updatePollTimer = setTimeout(function () { refreshDashboardUpdateStatus(true); }, 2500);
      }
    } catch (error) {
      const state = document.getElementById("rmpGithubUpdateState");
      if (state) state.textContent = "تعذر قراءة حالة التحديث: " + error.message;
    }
  }

  async function startDashboardUpdate() {
    const button = document.getElementById("rmpGithubUpdateButton");
    const state = document.getElementById("rmpGithubUpdateState");
    if (!button || button.disabled) return;
    if (!confirm("سيتم تحديث النظام وقد يعاد تشغيل خدمات RADIUS Manager وFreeRADIUS. هل تريد المتابعة؟")) return;
    if (updatePollTimer) clearTimeout(updatePollTimer);
    updatePollAttempts = 0;
    button.disabled = true;
    button.textContent = "جارٍ بدء التحديث…";
    if (state) state.textContent = "تم إرسال طلب التحديث إلى خادم Ubuntu…";
    try {
      const response = await fetch("/admin/update", { method: "POST", credentials: "same-origin" });
      if (!response.ok) {
        const detail = (await response.text()).slice(-1200);
        throw new Error(detail || ("HTTP " + response.status));
      }
      await refreshDashboardUpdateStatus(true);
    } catch (error) {
      if (state) state.textContent = "تعذر بدء التحديث: " + error.message;
      button.disabled = false;
      button.textContent = "إعادة المحاولة";
    }
  }

  const main = document.getElementById("mainContent");
  if (main) main.innerHTML = '<div class="p-8 text-center text-slate-400">جاري تحميل بيانات النظام من قاعدة البيانات...</div>';
  loadServerData().then(function () { loadAvailableUpdate(); }).catch(function (error) {
    apiLoaded = false;
    db.packages = [];
    db.subscribers = [];
    db.routers = [];
    db.invoices = [];
    db.users = [];
    if (main) main.innerHTML = '<div class="m-6 rounded-2xl border border-rose-500/30 bg-rose-500/10 p-5 text-rose-400"><h3 class="font-bold">تعذر تحميل بيانات النظام الحقيقية</h3><p class="text-sm mt-2">' + esc(error.message) + '</p><button onclick="refreshRMPData()" class="mt-3 px-4 py-2 rounded-xl bg-indigo-600 text-white">إعادة المحاولة</button></div>';
  });
})();