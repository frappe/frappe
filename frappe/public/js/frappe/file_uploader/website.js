// Website pages have no Desk import map.
import * as Vue from "../../../node_modules/vue/dist/vue.runtime.esm-browser.prod.js";
import Cropper from "../../../node_modules/cropperjs/dist/cropper.esm.js";
import "../../../node_modules/@popperjs/core/dist/umd/popper.min.js";
import installFileUploader from "./mount.js";

installFileUploader(Vue, Cropper, window.Popper.createPopper);
