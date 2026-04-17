// core/static/JS/modal.js

document.addEventListener('DOMContentLoaded', function() {
              const transferProducto = document.getElementById('transferProducto');
              const transferBodegaOrigen = document.getElementById('transferBodegaOrigen');
              const transferBodegaDestino = document.getElementById('transferBodegaDestino');
              const transferCantidad = document.getElementById('transferCantidad');
              const transferStockDisponible = document.getElementById('transferStockDisponible');
              const allDestinationBodegas = transferBodegaDestino
                ? Array.from(transferBodegaDestino.options)
                    .filter(option => option.value)
                    .map(option => ({ value: option.value, label: option.textContent }))
                : [];

              function getBodegaLabelById(bodegaId) {
                const found = allDestinationBodegas.find(item => item.value === String(bodegaId));
                return found ? found.label : `Bodega ${bodegaId}`;
              }

              function getProductsWithStock() {
                const products = {};
                document.querySelectorAll('tbody tr .btn-editar-producto').forEach(btn => {
                  const productoId = btn.dataset.productoId;
                  const sku = btn.dataset.productoSku || '';
                  const nombre = btn.dataset.productoNombre || '';
                  const bodegaStock = parseInt(btn.dataset.productoStock || '0', 10);

                  if (!productoId || Number.isNaN(bodegaStock) || bodegaStock <= 0) {
                    return;
                  }

                  if (!products[productoId]) {
                    products[productoId] = {
                      id: productoId,
                      sku,
                      nombre,
                      stock: 0,
                    };
                  }

                  products[productoId].stock += bodegaStock;
                });
                return Object.values(products);
              }

              function getOriginsForProduct(productoId) {
                const origins = {};
                if (!productoId) {
                  return origins;
                }

                document.querySelectorAll('tbody tr .btn-editar-producto').forEach(btn => {
                  if (btn.dataset.productoId !== String(productoId)) {
                    return;
                  }

                  const bodegaId = btn.dataset.bodegaId;
                  const stock = parseInt(btn.dataset.productoStock || '0', 10);

                  if (!bodegaId || Number.isNaN(stock) || stock <= 0) {
                    return;
                  }

                  if (!origins[bodegaId]) {
                    origins[bodegaId] = 0;
                  }
                  origins[bodegaId] += stock;
                });

                return origins;
              }

              function renderDestinationOptions(origenId) {
                if (!transferBodegaDestino) {
                  return;
                }

                transferBodegaDestino.innerHTML = '<option value="">Seleccione bodega destino</option>';

                if (!origenId) {
                  transferBodegaDestino.disabled = true;
                  return;
                }

                allDestinationBodegas.forEach(item => {
                  if (item.value === String(origenId)) {
                    return;
                  }

                  const option = document.createElement('option');
                  option.value = item.value;
                  option.textContent = item.label;
                  transferBodegaDestino.appendChild(option);
                });

                transferBodegaDestino.disabled = transferBodegaDestino.options.length <= 1;
              }

              function updateStockHint() {
                if (!transferBodegaOrigen || !transferCantidad || !transferStockDisponible) {
                  return;
                }

                const selectedOrigin = transferBodegaOrigen.options[transferBodegaOrigen.selectedIndex];
                const maxStock = selectedOrigin ? parseInt(selectedOrigin.dataset.stock || '0', 10) : 0;

                if (!selectedOrigin || !selectedOrigin.value || Number.isNaN(maxStock) || maxStock <= 0) {
                  transferCantidad.removeAttribute('max');
                  transferStockDisponible.textContent = 'Selecciona una bodega de origen valida.';
                  return;
                }

                transferCantidad.max = String(maxStock);
                if (transferCantidad.value && parseInt(transferCantidad.value, 10) > maxStock) {
                  transferCantidad.value = String(maxStock);
                }

                transferStockDisponible.textContent = `Stock disponible en origen: ${maxStock}`;
              }

              function renderOriginOptions(productoId) {
                if (!transferBodegaOrigen || !transferBodegaDestino || !transferCantidad || !transferStockDisponible) {
                  return;
                }

                transferBodegaOrigen.innerHTML = '<option value="">Seleccione bodega origen</option>';
                transferCantidad.value = '';
                transferCantidad.removeAttribute('max');

                if (!productoId) {
                  transferBodegaOrigen.disabled = true;
                  transferBodegaDestino.disabled = true;
                  transferStockDisponible.textContent = 'Selecciona un producto para ver bodegas con stock disponible.';
                  return;
                }

                const origins = getOriginsForProduct(productoId);
                const originEntries = Object.entries(origins);

                if (!originEntries.length) {
                  transferBodegaOrigen.disabled = true;
                  transferBodegaDestino.disabled = true;
                  transferStockDisponible.textContent = 'Este producto no tiene stock disponible para transferir.';
                  return;
                }

                originEntries.forEach(([bodegaId, stock]) => {
                  const option = document.createElement('option');
                  option.value = bodegaId;
                  option.dataset.stock = String(stock);
                  option.textContent = `${getBodegaLabelById(bodegaId)} (stock: ${stock})`;
                  transferBodegaOrigen.appendChild(option);
                });

                transferBodegaOrigen.disabled = false;
                renderDestinationOptions('');
                transferStockDisponible.textContent = 'Selecciona una bodega de origen para ver el stock disponible.';
              }

              function refreshTransferSelectors() {
                if (!transferProducto) {
                  return;
                }

                const productosConStock = getProductsWithStock();
                transferProducto.innerHTML = '<option value="">Seleccione un producto</option>';

                productosConStock.forEach(producto => {
                  const option = document.createElement('option');
                  option.value = producto.id;
                  option.textContent = `${producto.sku} - ${producto.nombre} (stock total: ${producto.stock})`;
                  transferProducto.appendChild(option);
                });

                const selectedProductoId = transferProducto.value;
                renderOriginOptions(selectedProductoId);
              }

              function resetTransferState() {
                if (!transferProducto || !transferBodegaOrigen || !transferBodegaDestino || !transferCantidad || !transferStockDisponible) {
                  return;
                }

                transferProducto.value = '';
                transferBodegaOrigen.innerHTML = '<option value="">Seleccione bodega origen</option>';
                transferBodegaDestino.innerHTML = '<option value="">Seleccione bodega destino</option>';
                transferBodegaOrigen.disabled = true;
                transferBodegaDestino.disabled = true;
                transferCantidad.value = '';
                transferCantidad.removeAttribute('max');
                transferStockDisponible.textContent = 'Selecciona un producto para ver bodegas con stock disponible.';
              }

              if (transferProducto && transferBodegaOrigen && transferBodegaDestino) {
                transferBodegaOrigen.disabled = true;
                transferBodegaDestino.disabled = true;

                transferProducto.addEventListener('change', function() {
                  renderOriginOptions(transferProducto.value);
                });

                transferBodegaOrigen.addEventListener('change', function() {
                  renderDestinationOptions(transferBodegaOrigen.value);
                  updateStockHint();
                });

                const transferModal = document.getElementById('modalTransferirProducto');
                if (transferModal) {
                  transferModal.addEventListener('shown.bs.modal', function() {
                    refreshTransferSelectors();
                    resetTransferState();
                  });

                  transferModal.addEventListener('hidden.bs.modal', function() {
                    resetTransferState();
                  });
                }
              }

              // Enviar formulario de eliminar producto por AJAX y actualizar tabla
              const formEliminar = document.getElementById('formEliminarProducto');
              const deleteConfirmText = document.getElementById('deleteConfirmText');
              const deleteConfirmValue = document.getElementById('deleteConfirmValue');
              const deleteProductoSubmit = document.getElementById('deleteProductoSubmit');
              const deleteProductoFeedback = document.getElementById('deleteProductoFeedback');
              const deleteSkuLabel = document.getElementById('deleteSkuLabel');
              const deleteNombreLabel = document.getElementById('deleteNombreLabel');
              const deleteBodegaLabel = document.getElementById('deleteBodegaLabel');
              const deleteStockLabel = document.getElementById('deleteStockLabel');

              function resetDeleteModalState() {
                if (!formEliminar) {
                  return;
                }

                formEliminar.reset();
                document.getElementById('deleteProductoId').value = '';
                document.getElementById('deleteBodegaId').value = '';
                if (deleteConfirmValue) {
                  deleteConfirmValue.value = '';
                }
                if (deleteConfirmText) {
                  deleteConfirmText.value = '';
                }
                if (deleteProductoSubmit) {
                  deleteProductoSubmit.disabled = true;
                }
                if (deleteProductoFeedback) {
                  deleteProductoFeedback.classList.add('d-none');
                  deleteProductoFeedback.textContent = '';
                }
                if (deleteSkuLabel) {
                  deleteSkuLabel.textContent = '-';
                }
                if (deleteNombreLabel) {
                  deleteNombreLabel.textContent = '-';
                }
                if (deleteBodegaLabel) {
                  deleteBodegaLabel.textContent = '-';
                }
                if (deleteStockLabel) {
                  deleteStockLabel.textContent = '0';
                }
              }

              function updateDeleteConfirmGate() {
                if (!deleteConfirmText || !deleteProductoSubmit || !deleteConfirmValue) {
                  return;
                }

                const isValid = deleteConfirmText.value.trim().toUpperCase() === 'ELIMINAR';
                deleteProductoSubmit.disabled = !isValid;
                deleteConfirmValue.value = isValid ? 'ELIMINAR' : '';
              }

              function normalizeErrorMessage(rawMessage, fallbackMessage) {
                if (!rawMessage) {
                  return fallbackMessage;
                }

                const trimmed = String(rawMessage).trim();
                if (trimmed.startsWith('<!DOCTYPE html') || trimmed.startsWith('<html')) {
                  return `${fallbackMessage}. Actualiza la pagina y vuelve a intentar.`;
                }
                return trimmed;
              }

              if (deleteConfirmText) {
                deleteConfirmText.addEventListener('input', updateDeleteConfirmGate);
              }

              if (formEliminar) {
                formEliminar.addEventListener('submit', function(e) {
                  e.preventDefault();

                  if (deleteConfirmText && deleteConfirmText.value.trim().toUpperCase() !== 'ELIMINAR') {
                    if (deleteProductoFeedback) {
                      deleteProductoFeedback.textContent = 'Debes escribir ELIMINAR para confirmar.';
                      deleteProductoFeedback.classList.remove('d-none');
                    }
                    return;
                  }

                  const formData = new FormData(formEliminar);
                  fetch(window.location.pathname + 'ajax/', {
                    method: 'POST',
                    headers: {
                      'X-CSRFToken': formData.get('csrfmiddlewaretoken'),
                    },
                    body: formData
                  })
                  .then(response => {
                    if (!response.ok) {
                      return response.text().then(errorText => {
                        throw new Error(errorText || 'Error al eliminar producto');
                      });
                    }
                    return response.text();
                  })
                  .then(html => {
                    document.querySelector('tbody').innerHTML = html;
                    refreshTransferSelectors();
                    // Cerrar el modal
                    const deleteModalElement = document.getElementById('modalEliminarProducto');
                    const modal = bootstrap.Modal.getOrCreateInstance(deleteModalElement);
                    modal.hide();
                    resetDeleteModalState();
                  })
                  .catch(error => {
                    if (deleteProductoFeedback) {
                      deleteProductoFeedback.textContent = normalizeErrorMessage(
                        error.message,
                        'Error al eliminar producto'
                      );
                      deleteProductoFeedback.classList.remove('d-none');
                    }
                  });
                });

                const deleteModalElement = document.getElementById('modalEliminarProducto');
                if (deleteModalElement) {
                  deleteModalElement.addEventListener('hidden.bs.modal', function() {
                    resetDeleteModalState();
                  });
                }
              }
            // Cargar datos en el modal de eliminar producto
            document.addEventListener('click', function(e) {
              if (e.target.classList.contains('btn-eliminar-producto')) {
                const btn = e.target;
                document.getElementById('deleteProductoId').value = btn.dataset.productoId;
                document.getElementById('deleteBodegaId').value = btn.dataset.bodegaId;
                if (deleteSkuLabel) {
                  deleteSkuLabel.textContent = btn.dataset.productoSku || '-';
                }
                if (deleteNombreLabel) {
                  deleteNombreLabel.textContent = btn.dataset.productoNombre || '-';
                }
                if (deleteBodegaLabel) {
                  deleteBodegaLabel.textContent = btn.dataset.bodegaNombre || '-';
                }
                if (deleteStockLabel) {
                  deleteStockLabel.textContent = btn.dataset.productoStock || '0';
                }
                if (deleteProductoFeedback) {
                  deleteProductoFeedback.classList.add('d-none');
                  deleteProductoFeedback.textContent = '';
                }
                updateDeleteConfirmGate();
              }
            });
        // Enviar formulario de agregar producto por AJAX y actualizar tabla
        const formAgregar = document.getElementById('formAgregarProducto');
        if (formAgregar) {
          const skuConflictModalElement = document.getElementById('modalSkuConflict');
          const skuConflictName = document.getElementById('skuConflictExistingName');
          const skuUseExistingBtn = document.getElementById('btnSkuUseExisting');
          const skuReplaceBtn = document.getElementById('btnSkuReplace');
          const skuConflictModal = skuConflictModalElement
            ? bootstrap.Modal.getOrCreateInstance(skuConflictModalElement)
            : null;

          const addConflictActionInput = document.createElement('input');
          addConflictActionInput.type = 'hidden';
          addConflictActionInput.name = 'sku_conflict_action';
          addConflictActionInput.id = 'addSkuConflictAction';
          formAgregar.appendChild(addConflictActionInput);

          function sendAddProductRequest(conflictAction) {
            addConflictActionInput.value = conflictAction || '';
            const formData = new FormData(formAgregar);
            return fetch(window.location.pathname + 'ajax/', {
              method: 'POST',
              headers: {
                'X-CSRFToken': formData.get('csrfmiddlewaretoken'),
                'X-Expect-Json': '1',
              },
              body: formData
            });
          }

          function updateBodegaTables(payload) {
            const productosBody = document.getElementById('productosTableBody');
            const entradasBody = document.getElementById('entradasTableBody');

            if (productosBody && payload.productos_html !== undefined) {
              productosBody.innerHTML = payload.productos_html;
            }
            if (entradasBody && payload.entradas_html !== undefined) {
              entradasBody.innerHTML = payload.entradas_html;
            }
          }

          function promptSkuConflict(existingName) {
            if (!skuConflictModal || !skuUseExistingBtn || !skuReplaceBtn) {
              return Promise.reject(new Error('No fue posible abrir el modal de conflicto de SKU.'));
            }

            return new Promise((resolve, reject) => {
              let settled = false;

              function cleanup() {
                skuUseExistingBtn.removeEventListener('click', onUseExisting);
                skuReplaceBtn.removeEventListener('click', onReplace);
                skuConflictModalElement.removeEventListener('hidden.bs.modal', onHidden);
              }

              function onUseExisting() {
                settled = true;
                cleanup();
                skuConflictModal.hide();
                resolve('use_existing');
              }

              function onReplace() {
                settled = true;
                cleanup();
                skuConflictModal.hide();
                resolve('replace_product');
              }

              function onHidden() {
                if (!settled) {
                  cleanup();
                  reject(new Error('Operacion cancelada por el usuario.'));
                }
              }

              skuUseExistingBtn.addEventListener('click', onUseExisting);
              skuReplaceBtn.addEventListener('click', onReplace);
              skuConflictModalElement.addEventListener('hidden.bs.modal', onHidden);
              if (skuConflictName) {
                skuConflictName.textContent = existingName || '-';
              }
              skuConflictModal.show();
            });
          }

          formAgregar.addEventListener('submit', function(e) {
            e.preventDefault();
            sendAddProductRequest('')
            .then(response => {
              if (response.status === 409) {
                return response.text().then(conflictText => {
                  const parts = conflictText.split('|');
                  if (parts[0] !== 'CONFLICT_SKU') {
                    throw new Error(conflictText || 'Conflicto de SKU al agregar producto.');
                  }

                  const existingName = parts[2] || 'producto existente';
                  return promptSkuConflict(existingName).then(selectedAction => sendAddProductRequest(selectedAction));
                });
              }

              return response;
            })
            .then(response => {
              if (!response.ok) {
                return response.text().then(errorText => {
                  throw new Error(errorText || 'Error al agregar producto');
                });
              }
              const contentType = response.headers.get('content-type') || '';
              if (contentType.includes('application/json')) {
                return response.json();
              }
              return response.text().then(html => ({ productos_html: html }));
            })
            .then(payload => {
              updateBodegaTables(payload);
              refreshTransferSelectors();
              // Cerrar el modal
              const modal = bootstrap.Modal.getOrCreateInstance(document.getElementById('modalAgregarProducto'));
              modal.hide();
              formAgregar.reset();
              addConflictActionInput.value = '';
            })
            .catch(error => {
              if (error.message !== 'Operacion cancelada por el usuario.') {
                alert(error.message || 'Error al agregar producto');
              }
            });
          });
        }
      // Enviar formulario de edición por AJAX y actualizar tabla
      const formEditar = document.getElementById('formEditarProducto');
      if (formEditar) {
        formEditar.addEventListener('submit', function(e) {
          e.preventDefault();
          const formData = new FormData(formEditar);
          fetch(window.location.pathname + 'ajax/', {
            method: 'POST',
            headers: {
              'X-CSRFToken': formData.get('csrfmiddlewaretoken'),
            },
            body: formData
          })
          .then(response => response.text())
          .then(html => {
            document.querySelector('tbody').innerHTML = html;
            refreshTransferSelectors();
            // Cerrar el modal
            const modal = bootstrap.Modal.getOrCreateInstance(document.getElementById('modalEditarProducto'));
            modal.hide();
          })
          .catch(error => {
            alert('Error al editar producto');
          });
        });
      }

      // Enviar formulario de transferencia por AJAX y actualizar tabla
      const formTransferir = document.getElementById('formTransferirProducto');
      if (formTransferir) {
        formTransferir.addEventListener('submit', function(e) {
          e.preventDefault();
          const formData = new FormData(formTransferir);
          fetch(window.location.pathname + 'ajax/', {
            method: 'POST',
            headers: {
              'X-CSRFToken': formData.get('csrfmiddlewaretoken'),
            },
            body: formData
          })
          .then(response => {
            if (!response.ok) {
              return response.text().then(errorText => {
                throw new Error(errorText || 'Error al transferir producto');
              });
            }
            return response.text();
          })
          .then(html => {
            document.querySelector('tbody').innerHTML = html;
            refreshTransferSelectors();
            const modal = bootstrap.Modal.getOrCreateInstance(document.getElementById('modalTransferirProducto'));
            modal.hide();
            formTransferir.reset();
          })
          .catch(error => {
            alert(error.message || 'Error al transferir producto');
          });
        });
      }

    // Cargar datos en el modal de editar producto
    document.addEventListener('click', function(e) {
      if (e.target.classList.contains('btn-editar-producto')) {
        const btn = e.target;
        document.getElementById('editProductoId').value = btn.dataset.productoId;
        document.getElementById('editSku').value = btn.dataset.productoSku;
        document.getElementById('editNombre').value = btn.dataset.productoNombre;
        document.getElementById('editCategoria').value = btn.dataset.productoCategoria;
        document.getElementById('editUnidadMedida').value = btn.dataset.productoUnidad;
        document.getElementById('editCostoRef').value = btn.dataset.productoCosto || '';
        document.getElementById('editPrecioRef').value = btn.dataset.productoPrecio || '';
        // Estado: True/False como string
        let activo = btn.dataset.productoActivo;
        if (activo === 'True' || activo === 'true' || activo === true) {
          document.getElementById('editActivo').value = 'True';
        } else {
          document.getElementById('editActivo').value = 'False';
        }
        document.getElementById('editStock').value = btn.dataset.productoStock || '';
        document.getElementById('editBodegaId').value = btn.dataset.bodegaId || '';
      }
    });
  document.querySelectorAll('[data-modal-target]').forEach(function(btn) {
    btn.addEventListener('click', function() {
      const modalId = btn.getAttribute('data-modal-target');
      const modal = document.getElementById(modalId);
      if (modal) {
        const bsModal = new bootstrap.Modal(modal);
        bsModal.show();
        // Guardar el botón que abrió el modal
        modal._triggerBtn = btn;
      }
    });
  });

  // Manejar el cierre del modal y devolver el foco
  const modal = document.getElementById('modalRegistrarBodega');
  if (modal) {
    modal.addEventListener('hidden.bs.modal', function () {
      if (modal._triggerBtn) {
        modal._triggerBtn.focus();
      }
    });
  }

  // El formulario ahora se procesa en el backend por Django. No se necesita JS para el submit.
});
