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
});
