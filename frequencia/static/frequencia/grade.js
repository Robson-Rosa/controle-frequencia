// Grade de lançamento: colore as células e pede ao servidor os índices da linha
// (a regra de cálculo existe somente no Python). Sem bibliotecas externas.
(function () {
  "use strict";
  var tabela = document.getElementById("grade");
  if (!tabela) { return; }

  var url = tabela.dataset.urlIndices;
  var ano = Number(tabela.dataset.ano);
  var mes = Number(tabela.dataset.mes);
  var cores = JSON.parse(document.getElementById("cores-codigos").textContent);
  var campoCsrf = document.querySelector("input[name=csrfmiddlewaretoken]");
  var csrf = campoCsrf ? campoCsrf.value : "";
  var aviso = document.getElementById("aviso-alteracao");
  var alterado = false;

  function pintar(select) {
    var cor = cores[select.value] || {};
    var celula = select.parentElement;
    celula.style.background = cor.fundo || "";
    celula.style.color = cor.fonte || "";
  }

  function atualizarIndices(linha) {
    var codigos = Array.prototype.map.call(
      linha.querySelectorAll("select.celula"), function (s) { return s.value; });
    fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify({ ano: ano, mes: mes, codigos: codigos })
    }).then(function (resp) {
      if (!resp.ok) { throw new Error("falha"); }
      return resp.json();
    }).then(function (dados) {
      ["da", "aa", "ale", "gap", "ins"].forEach(function (chave) {
        linha.querySelector('[data-i="' + chave + '"]').textContent = dados[chave];
      });
    }).catch(function () {
      linha.querySelectorAll("[data-i]").forEach(function (td) { td.textContent = "?"; });
    });
  }

  tabela.addEventListener("change", function (evento) {
    var select = evento.target;
    if (!select.classList.contains("celula")) { return; }
    pintar(select);
    atualizarIndices(select.closest("tr"));
    alterado = true;
    if (aviso) { aviso.hidden = false; }
  });

  document.getElementById("form-grade").addEventListener("submit", function () { alterado = false; });
  window.addEventListener("beforeunload", function (evento) {
    if (alterado) { evento.preventDefault(); evento.returnValue = ""; }
  });
})();
