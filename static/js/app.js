document.addEventListener("DOMContentLoaded", function () {
  const purchaseForm = document.getElementById("purchaseForm");
  const photoInput = document.getElementById("photo");
  const previewWrapper = document.getElementById("photoPreviewWrapper");
  const previewImg = document.getElementById("photoPreview");
  const sizeError = document.getElementById("photoSizeError");
  const submitBtn = document.getElementById("submitBtn");
  const MAX_BYTES = 5 * 1024 * 1024; // 5 MB

  if (photoInput) {
    photoInput.addEventListener("change", function () {
      const file = photoInput.files && photoInput.files[0];
      if (!file) {
        if (previewWrapper) previewWrapper.classList.add("d-none");
        if (sizeError) sizeError.classList.add("d-none");
        return;
      }

      if (file.size > MAX_BYTES) {
        if (sizeError) sizeError.classList.remove("d-none");
        photoInput.value = "";
        if (previewWrapper) previewWrapper.classList.add("d-none");
        return;
      }

      if (sizeError) sizeError.classList.add("d-none");

      if (previewWrapper && previewImg && file.type.startsWith("image/")) {
        const objectUrl = URL.createObjectURL(file);
        previewImg.onload = function () {
          URL.revokeObjectURL(objectUrl);
        };
        previewImg.src = objectUrl;
        previewWrapper.classList.remove("d-none");
      }
    });
  }

  if (purchaseForm && submitBtn) {
    let submitted = false;
    purchaseForm.addEventListener("submit", function (event) {
      if (submitted) {
        event.preventDefault();
        return;
      }
      if (!purchaseForm.checkValidity()) {
        return;
      }
      submitted = true;
      submitBtn.disabled = true;
      const label = submitBtn.querySelector(".submit-label");
      const loading = submitBtn.querySelector(".submit-loading");
      if (label) label.classList.add("d-none");
      if (loading) loading.classList.remove("d-none");
    });
  }

  // Full-size photo preview modal handler (used on History page)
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

