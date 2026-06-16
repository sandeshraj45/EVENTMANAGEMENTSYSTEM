setTimeout(function () {
    var alerts = document.querySelectorAll(".flash");
    alerts.forEach(function (alertBox) {
        alertBox.style.opacity = "0";
        setTimeout(function () {
            alertBox.remove();
        }, 300);
    });
}, 3000);

var menuToggle = document.getElementById("menuToggle");
var menuDropdown = document.getElementById("menuDropdown");

function setMenuTabOrder(isOpen) {
    if (!menuDropdown) {
        return;
    }
    var links = menuDropdown.querySelectorAll("a");
    links.forEach(function (link) {
        link.tabIndex = isOpen ? 0 : -1;
    });
}

if (menuToggle && menuDropdown) {
    setMenuTabOrder(false);

    menuToggle.addEventListener("click", function () {
        var isOpen = menuDropdown.classList.toggle("show");
        setMenuTabOrder(isOpen);
    });

    document.addEventListener("click", function (event) {
        var isMenuClick = menuToggle.contains(event.target) || menuDropdown.contains(event.target);
        if (!isMenuClick) {
            menuDropdown.classList.remove("show");
            setMenuTabOrder(false);
        }
    });
}
