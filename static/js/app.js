document.addEventListener("DOMContentLoaded", function () {
  const purchaseForm = document.getElementById("purchaseForm");
  const photoInput = document.getElementById("photo");
  const nativeCameraInput = document.getElementById("nativeCameraInput");
  const galleryInput = document.getElementById("galleryInput");

  const photoActionButtons = document.getElementById("photoActionButtons");
  const openCameraBtn = document.getElementById("openCameraBtn");
  const uploadGalleryBtn = document.getElementById("uploadGalleryBtn");
  const retakePhotoBtn = document.getElementById("retakePhotoBtn");

  const cameraContainer = document.getElementById("cameraContainer");
  const cameraVideo = document.getElementById("cameraVideo");
  const capturePhotoBtn = document.getElementById("capturePhotoBtn");
  const switchCameraBtn = document.getElementById("switchCameraBtn");
  const closeCameraBtn = document.getElementById("closeCameraBtn");

  const previewWrapper = document.getElementById("photoPreviewWrapper");
  const previewImg = document.getElementById("photoPreview");
  const photoInfoBadge = document.getElementById("photoInfoBadge");
  const sizeError = document.getElementById("photoSizeError");
  const requiredError = document.getElementById("photoRequiredError");
  const submitBtn = document.getElementById("submitBtn");

  const MAX_BYTES = 5 * 1024 * 1024; // 5 MB server limit
  const MAX_DIMENSION = 1600; // Resize large 12MP-48MP mobile photos for fast upload

  let activeStream = null;
  let facingMode = "environment";
  let currentObjectUrl = null;

  function stopCameraStream() {
    if (activeStream) {
      activeStream.getTracks().forEach(function (track) {
        track.stop();
      });
      activeStream = null;
    }
    if (cameraVideo) {
      cameraVideo.srcObject = null;
    }
  }

  function closeCameraUI() {
    stopCameraStream();
    if (cameraContainer) cameraContainer.classList.add("d-none");
    if (photoActionButtons) photoActionButtons.classList.remove("d-none");
  }

  function formatFileSize(bytes) {
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return Math.round(bytes / 1024) + " KB";
    return (bytes / (1024 * 1024)).toFixed(2) + " MB";
  }

  function assignFileToInput(file) {
    if (!photoInput) return false;

    if (file.size > MAX_BYTES) {
      if (sizeError) sizeError.classList.remove("d-none");
      photoInput.value = "";
      if (previewWrapper) previewWrapper.classList.add("d-none");
      return false;
    }

    const dt = new DataTransfer();
    dt.items.add(file);
    photoInput.files = dt.files;

    if (sizeError) sizeError.classList.add("d-none");
    if (requiredError) requiredError.classList.add("d-none");

    if (previewWrapper && previewImg) {
      if (currentObjectUrl) {
        URL.revokeObjectURL(currentObjectUrl);
      }
      currentObjectUrl = URL.createObjectURL(file);
      previewImg.src = currentObjectUrl;
      previewWrapper.classList.remove("d-none");
    }

    if (photoInfoBadge) {
      photoInfoBadge.innerHTML =
        '<i class="bi bi-check-circle-fill me-1"></i> Photo ready (' +
        formatFileSize(file.size) +
        ")";
    }
    return true;
  }

  function compressAndSetImage(file) {
    return new Promise(function (resolve) {
      if (!file.type.startsWith("image/")) {
        assignFileToInput(file);
        resolve();
        return;
      }

      const img = new Image();
      const tempUrl = URL.createObjectURL(file);

      img.onload = function () {
        URL.revokeObjectURL(tempUrl);
        let width = img.naturalWidth || img.width;
        let height = img.naturalHeight || img.height;

        const needsResize =
          width > MAX_DIMENSION ||
          height > MAX_DIMENSION ||
          file.size > 1.5 * 1024 * 1024;
        if (
          !needsResize &&
          (file.type === "image/jpeg" ||
            file.type === "image/png" ||
            file.type === "image/webp")
        ) {
          assignFileToInput(file);
          resolve();
          return;
        }

        if (width > MAX_DIMENSION || height > MAX_DIMENSION) {
          const ratio = Math.min(MAX_DIMENSION / width, MAX_DIMENSION / height);
          width = Math.round(width * ratio);
          height = Math.round(height * ratio);
        }

        const canvas = document.createElement("canvas");
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(img, 0, 0, width, height);

        canvas.toBlob(
          function (blob) {
            if (!blob) {
              assignFileToInput(file);
              resolve();
              return;
            }
            const compressedFile = new File([blob], "gallon_photo.jpg", {
              type: "image/jpeg",
              lastModified: Date.now(),
            });
            assignFileToInput(compressedFile);
            resolve();
          },
          "image/jpeg",
          0.84
        );
      };

      img.onerror = function () {
        URL.revokeObjectURL(tempUrl);
        assignFileToInput(file);
        resolve();
      };

      img.src = tempUrl;
    });
  }

  async function startLiveCamera() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      if (nativeCameraInput) nativeCameraInput.click();
      return;
    }

    stopCameraStream();
    try {
      activeStream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: { ideal: facingMode },
          width: { ideal: 1280 },
          height: { ideal: 960 },
        },
        audio: false,
      });

      if (cameraVideo) {
        cameraVideo.srcObject = activeStream;
        await cameraVideo.play();
      }
      if (photoActionButtons) photoActionButtons.classList.add("d-none");
      if (cameraContainer) cameraContainer.classList.remove("d-none");
      if (requiredError) requiredError.classList.add("d-none");
    } catch (_err) {
      closeCameraUI();
      if (nativeCameraInput) nativeCameraInput.click();
    }
  }

  if (openCameraBtn) {
    openCameraBtn.addEventListener("click", function () {
      startLiveCamera();
    });
  }

  if (retakePhotoBtn) {
    retakePhotoBtn.addEventListener("click", function () {
      startLiveCamera();
    });
  }

  if (switchCameraBtn) {
    switchCameraBtn.addEventListener("click", function () {
      facingMode = facingMode === "environment" ? "user" : "environment";
      startLiveCamera();
    });
  }

  if (closeCameraBtn) {
    closeCameraBtn.addEventListener("click", function () {
      closeCameraUI();
    });
  }

  if (capturePhotoBtn && cameraVideo) {
    capturePhotoBtn.addEventListener("click", function () {
      const vw = cameraVideo.videoWidth || 1280;
      const vh = cameraVideo.videoHeight || 960;
      let width = vw;
      let height = vh;

      if (width > MAX_DIMENSION || height > MAX_DIMENSION) {
        const ratio = Math.min(MAX_DIMENSION / width, MAX_DIMENSION / height);
        width = Math.round(width * ratio);
        height = Math.round(height * ratio);
      }

      const canvas = document.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(cameraVideo, 0, 0, width, height);

      closeCameraUI();

      canvas.toBlob(
        function (blob) {
          if (!blob) return;
          const capturedFile = new File([blob], "camera_gallon.jpg", {
            type: "image/jpeg",
            lastModified: Date.now(),
          });
          assignFileToInput(capturedFile);
        },
        "image/jpeg",
        0.86
      );
    });
  }

  if (uploadGalleryBtn && galleryInput) {
    uploadGalleryBtn.addEventListener("click", function () {
      galleryInput.click();
    });
  }

  if (nativeCameraInput) {
    nativeCameraInput.addEventListener("change", function () {
      const file = nativeCameraInput.files && nativeCameraInput.files[0];
      if (file) {
        compressAndSetImage(file);
      }
    });
  }

  if (galleryInput) {
    galleryInput.addEventListener("change", function () {
      const file = galleryInput.files && galleryInput.files[0];
      if (file) {
        compressAndSetImage(file);
      }
    });
  }

  window.addEventListener("pagehide", stopCameraStream);

  if (purchaseForm && submitBtn) {
    let submitted = false;
    purchaseForm.addEventListener("submit", function (event) {
      if (submitted) {
        event.preventDefault();
        return;
      }

      if (!photoInput || !photoInput.files || photoInput.files.length === 0) {
        event.preventDefault();
        if (requiredError) {
          requiredError.classList.remove("d-none");
          requiredError.scrollIntoView({ behavior: "smooth", block: "center" });
        }
        return;
      }

      if (!purchaseForm.checkValidity()) {
        return;
      }

      stopCameraStream();
      submitted = true;
      submitBtn.disabled = true;
      const label = submitBtn.querySelector(".submit-label");
      const loading = submitBtn.querySelector(".submit-loading");
      if (label) label.classList.add("d-none");
      if (loading) loading.classList.remove("d-none");
    });
  }

  const photoModal = document.getElementById("photoPreviewModal");
  if (photoModal) {
    photoModal.addEventListener("show.bs.modal", function (event) {
      const trigger = event.relatedTarget;
      if (!trigger) return;
      const fullSrc = trigger.getAttribute("data-photo-src") || "";
      const caption = trigger.getAttribute("data-photo-caption") || "";
      const modalImg = document.getElementById("modalFullPhoto");
      const modalCaption = document.getElementById("modalPhotoCaption");
      if (modalImg) modalImg.src = fullSrc;
      if (modalCaption) modalCaption.textContent = caption;
    });
  }

  // Drag-and-drop & arrow reordering for employee rotation list (/admin/employees)
  const sortableList = document.getElementById("employeeSortableList");
  if (sortableList) {
    const reorderUrl = sortableList.getAttribute("data-reorder-url");
    const reorderToken = sortableList.getAttribute("data-reorder-token");
    const statusText = document.getElementById("reorderStatusText");
    const summaryNextName = document.getElementById("summaryNextName");
    const summaryNextPos = document.getElementById("summaryNextPos");

    let savedOrderIds = getCurrentOrderIds();
    let draggingItem = null;
    let dragStartY = 0;
    let isSaving = false;

    function getItems() {
      return Array.from(sortableList.querySelectorAll(".employee-item"));
    }

    function getCurrentOrderIds() {
      return getItems().map(function (el) {
        return Number(el.getAttribute("data-employee-id"));
      });
    }

    function arraysEqual(a, b) {
      if (a.length !== b.length) return false;
      for (let i = 0; i < a.length; i++) {
        if (a[i] !== b[i]) return false;
      }
      return true;
    }

    function showReorderStatus(message, toneClass) {
      if (!statusText) return;
      statusText.className = "small fw-medium " + toneClass;
      statusText.textContent = message;
    }

    function restoreOrder(orderIds) {
      const itemMap = new Map();
      getItems().forEach(function (el) {
        itemMap.set(Number(el.getAttribute("data-employee-id")), el);
      });
      orderIds.forEach(function (id) {
        const el = itemMap.get(id);
        if (el) sortableList.appendChild(el);
      });
      refreshRotationPreview();
    }

    function refreshRotationPreview() {
      const items = getItems();
      const activeItems = items.filter(function (el) {
        return el.getAttribute("data-is-active") === "1";
      });

      // Compute who is next in rotation (mirrors backend calculate_rotation_state)
      let nextItem = null;
      let nextPos = 0;
      const latestIdx = items.findIndex(function (el) {
        return el.getAttribute("data-is-latest") === "1";
      });

      if (activeItems.length > 0) {
        if (latestIdx === -1) {
          nextItem = activeItems[0];
        } else {
          const wrapped = items.slice(latestIdx + 1).concat(items.slice(0, latestIdx));
          nextItem =
            wrapped.find(function (el) {
              return el.getAttribute("data-is-active") === "1";
            }) || activeItems[0];
        }
        nextPos = activeItems.indexOf(nextItem) + 1;
      }

      let activeCounter = 0;
      items.forEach(function (el, idx) {
        const isActive = el.getAttribute("data-is-active") === "1";
        const isNext = el === nextItem;

        el.classList.toggle("bg-brand-subtle", isNext);
        el.classList.toggle("bg-opacity-50", isNext);

        const orderBadge = el.querySelector(".employee-order-badge");
        if (orderBadge) {
          if (isActive) {
            activeCounter += 1;
            orderBadge.textContent = "#" + activeCounter;
          } else {
            orderBadge.textContent = "Off";
          }
          orderBadge.classList.toggle("bg-info", isNext);
          orderBadge.classList.toggle("text-dark", isNext);
          orderBadge.classList.toggle("bg-secondary-subtle", isActive && !isNext);
          orderBadge.classList.toggle("text-secondary", isActive && !isNext);
          orderBadge.classList.toggle("bg-light", !isActive);
          orderBadge.classList.toggle("text-muted", !isActive);
          orderBadge.classList.toggle("border", !isActive);
        }

        const nextBadge = el.querySelector(".employee-next-badge");
        if (nextBadge) {
          nextBadge.classList.toggle("d-none", !isNext);
        }

        const upBtn = el.querySelector(".move-up-btn");
        const downBtn = el.querySelector(".move-down-btn");
        if (upBtn) upBtn.disabled = idx === 0;
        if (downBtn) downBtn.disabled = idx === items.length - 1;
      });

      if (summaryNextName) {
        summaryNextName.textContent = nextItem
          ? nextItem.getAttribute("data-employee-name") || "None"
          : "None";
      }
      if (summaryNextPos) {
        summaryNextPos.textContent = nextItem
          ? "(Turn " + nextPos + " of " + activeItems.length + ")"
          : "";
      }
    }

    async function persistOrder() {
      const currentOrder = getCurrentOrderIds();
      if (arraysEqual(currentOrder, savedOrderIds) || isSaving) {
        return;
      }

      isSaving = true;
      showReorderStatus("Saving...", "text-muted");

      try {
        const resp = await fetch(reorderUrl, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": reorderToken || "",
          },
          body: JSON.stringify({
            order: currentOrder,
            token: reorderToken,
          }),
        });
        const data = await resp.json().catch(function () {
          return {};
        });

        if (!resp.ok || !data.ok) {
          restoreOrder(savedOrderIds);
          showReorderStatus(data.error || "Failed to save order.", "text-danger");
          return;
        }

        savedOrderIds = Array.isArray(data.order) ? data.order.map(Number) : currentOrder;
        refreshRotationPreview();
        showReorderStatus(
          data.next_employee_name
            ? "Saved! Next: " + data.next_employee_name
            : "Rotation saved!",
          "text-success"
        );
      } catch (_err) {
        restoreOrder(savedOrderIds);
        showReorderStatus("Network error while saving order.", "text-danger");
      } finally {
        isSaving = false;
        // If user dragged again while a save was in flight, save the latest order
        if (!arraysEqual(getCurrentOrderIds(), savedOrderIds)) {
          persistOrder();
        }
      }
    }

    // Pointer-based drag & drop (works on both desktop mouse and mobile touch)
    sortableList.addEventListener("pointerdown", function (event) {
      const handle = event.target.closest(".drag-handle");
      if (!handle) return;
      if (event.button !== undefined && event.button !== 0 && event.pointerType === "mouse") {
        return;
      }

      const item = handle.closest(".employee-item");
      if (!item) return;

      event.preventDefault();
      draggingItem = item;
      dragStartY = event.clientY;
      draggingItem.classList.add("is-dragging");
      if (handle.setPointerCapture) {
        try {
          handle.setPointerCapture(event.pointerId);
        } catch (_err) {
          // Ignore browsers that reject synthetic pointer capture
        }
      }

      function onPointerMove(moveEvent) {
        if (!draggingItem) return;
        const deltaY = moveEvent.clientY - dragStartY;
        draggingItem.style.transform = "translateY(" + deltaY + "px)";

        const siblings = getItems().filter(function (el) {
          return el !== draggingItem;
        });

        for (let i = 0; i < siblings.length; i++) {
          const sibling = siblings[i];
          const rect = sibling.getBoundingClientRect();
          const midY = rect.top + rect.height / 2;

          if (
            moveEvent.clientY < midY &&
            sibling.compareDocumentPosition(draggingItem) & Node.DOCUMENT_POSITION_FOLLOWING
          ) {
            const beforeTop = draggingItem.offsetTop;
            sortableList.insertBefore(draggingItem, sibling);
            dragStartY += draggingItem.offsetTop - beforeTop;
            draggingItem.style.transform = "translateY(" + (moveEvent.clientY - dragStartY) + "px)";
            refreshRotationPreview();
            break;
          }
          if (
            moveEvent.clientY > midY &&
            sibling.compareDocumentPosition(draggingItem) & Node.DOCUMENT_POSITION_PRECEDING
          ) {
            const beforeTop = draggingItem.offsetTop;
            sortableList.insertBefore(draggingItem, sibling.nextSibling);
            dragStartY += draggingItem.offsetTop - beforeTop;
            draggingItem.style.transform = "translateY(" + (moveEvent.clientY - dragStartY) + "px)";
            refreshRotationPreview();
            break;
          }
        }
      }

      function onPointerEnd() {
        if (!draggingItem) return;
        draggingItem.style.transform = "";
        draggingItem.classList.remove("is-dragging");
        draggingItem = null;

        document.removeEventListener("pointermove", onPointerMove);
        document.removeEventListener("pointerup", onPointerEnd);
        document.removeEventListener("pointercancel", onPointerEnd);

        refreshRotationPreview();
        persistOrder();
      }

      document.addEventListener("pointermove", onPointerMove);
      document.addEventListener("pointerup", onPointerEnd);
      document.addEventListener("pointercancel", onPointerEnd);
    });

    // Up / Down arrow button fallback
    sortableList.addEventListener("click", function (event) {
      const upBtn = event.target.closest(".move-up-btn");
      const downBtn = event.target.closest(".move-down-btn");
      if (!upBtn && !downBtn) return;

      const item = event.target.closest(".employee-item");
      if (!item) return;

      if (upBtn && item.previousElementSibling) {
        sortableList.insertBefore(item, item.previousElementSibling);
      } else if (downBtn && item.nextElementSibling) {
        sortableList.insertBefore(item.nextElementSibling, item);
      } else {
        return;
      }

      refreshRotationPreview();
      persistOrder();
    });

    refreshRotationPreview();
  }
});
