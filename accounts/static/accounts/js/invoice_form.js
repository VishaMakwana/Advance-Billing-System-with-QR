(function () {
    "use strict";

    document.addEventListener("DOMContentLoaded", function () {
        const itemContainer = document.getElementById("invoice-items");
        const totalFormsInput = document.getElementById("id_items-TOTAL_FORMS");
        const addItemButton = document.getElementById("add-invoice-item");
        const emptyItemTemplate = document.getElementById("empty-invoice-item");
        const invoiceTotalOutput = document.getElementById("invoice-total");
        const productDataElement = document.getElementById("invoice-product-data");

        if (
            !itemContainer ||
            !totalFormsInput ||
            !addItemButton ||
            !emptyItemTemplate ||
            !invoiceTotalOutput ||
            !productDataElement
        ) {
            return;
        }

        const products = JSON.parse(productDataElement.textContent);

        function parseHundredths(value) {
            const parts = String(value).match(/^(\d+)(?:\.(\d{1,2}))?$/);
            if (!parts) {
                return null;
            }
            return BigInt(parts[1]) * 100n + BigInt((parts[2] || "").padEnd(2, "0") || "0");
        }

        function formatCents(cents) {
            return `${cents / 100n}.${String(cents % 100n).padStart(2, "0")}`;
        }

        function updateInvoiceTotal() {
            let invoiceTotalCents = 0n;
            let hasInvalidRow = false;

            itemContainer.querySelectorAll("[data-invoice-item]").forEach(function (row) {
                const deleteInput = row.querySelector('input[name$="-DELETE"]');
                if (deleteInput && deleteInput.checked) {
                    row.hidden = true;
                    row.querySelectorAll("select, input, textarea").forEach(function (input) {
                        if (input !== deleteInput) {
                            input.disabled = true;
                        }
                    });
                    return;
                }

                row.hidden = false;

                const productSelect = row.querySelector('select[name$="-product"]');
                const quantityInput = row.querySelector('input[name$="-quantity"]');
                const discountInput = row.querySelector('input[name$="-discount_rate"]');
                const itemTotalOutput = row.querySelector("[data-item-total]");
                const product = productSelect && products[productSelect.value];
                const quantity = quantityInput ? Number(quantityInput.value) : NaN;
                const priceCents = product ? parseHundredths(product.price) : null;
                const gstRate = product ? parseHundredths(product.gst_rate) : null;
                const discountRate = discountInput
                    ? parseHundredths(discountInput.value)
                    : null;

                if (
                    priceCents === null ||
                    gstRate === null ||
                    discountRate === null ||
                    !Number.isSafeInteger(quantity) ||
                    quantity < 1 ||
                    discountRate > 10000n
                ) {
                    itemTotalOutput.textContent = "—";
                    hasInvalidRow = true;
                    return;
                }

                const numerator =
                    priceCents *
                    BigInt(quantity) *
                    (10000n - discountRate) *
                    (10000n + gstRate);
                const itemTotalCents = (numerator + 50000000n) / 100000000n;
                itemTotalOutput.textContent = formatCents(itemTotalCents);
                invoiceTotalCents += itemTotalCents;
            });

            invoiceTotalOutput.textContent = hasInvalidRow
                ? "—"
                : formatCents(invoiceTotalCents);
        }

        function initializeRow(row) {
            const deleteInput = row.querySelector('input[name$="-DELETE"]');
            const removeButton = row.querySelector("[data-remove-item]");

            if (removeButton && deleteInput) {
                removeButton.addEventListener("click", function () {
                    deleteInput.checked = true;
                    updateInvoiceTotal();
                });
            }

            row.querySelectorAll("select, input").forEach(function (input) {
                if (input !== deleteInput) {
                    input.addEventListener("input", updateInvoiceTotal);
                    input.addEventListener("change", updateInvoiceTotal);
                }
            });
        }

        itemContainer.querySelectorAll("[data-invoice-item]").forEach(initializeRow);
        addItemButton.addEventListener("click", function () {
            const index = Number(totalFormsInput.value);
            const newRow = emptyItemTemplate.innerHTML.replace(/__prefix__/g, String(index));
            itemContainer.insertAdjacentHTML("beforeend", newRow);
            totalFormsInput.value = String(index + 1);
            initializeRow(itemContainer.lastElementChild);
            updateInvoiceTotal();
        });

        updateInvoiceTotal();
    });
})();
