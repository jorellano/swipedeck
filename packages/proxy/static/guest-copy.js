/* SwipeDeck view-only preview helper.
   Hides the Confirm button in the optional read-only preview mode.
   Reviewers can swipe all cards and copy their picks (Yes, No, Skipped, Other). */
(function(){
  "use strict";
  function applyGuestMode(){
    const confirmBtn = document.getElementById("confirmBtn");
    if(confirmBtn){
      confirmBtn.remove();
    }
    const status = document.getElementById("confirmStatus");
    if(status && !status.textContent){
      status.textContent = "View-only preview. Use Copy picks to share your choices.";
    }
  }
  if(document.readyState === "loading"){
    document.addEventListener("DOMContentLoaded", applyGuestMode);
  } else {
    applyGuestMode();
  }
})();
