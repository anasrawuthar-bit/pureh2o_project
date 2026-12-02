package com.corezyn.pureh2o.admin

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.fragment.app.Fragment

class AdminLoginFragment : Fragment() {

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View? {
        val view = inflater.inflate(R.layout.fragment_admin_login, container, false)

        val serverUrlInput = view.findViewById<EditText>(R.id.adminServerUrlInput)
        val usernameInput = view.findViewById<EditText>(R.id.adminUsernameInput)
        val passwordInput = view.findViewById<EditText>(R.id.adminPasswordInput)
        val loginBtn = view.findViewById<Button>(R.id.adminLoginBtn)
        val progressBar = view.findViewById<ProgressBar>(R.id.adminLoginProgressBar)
        val errorText = view.findViewById<TextView>(R.id.adminLoginErrorText)

        val savedUrl = AdminApiClient.getServerUrl()
        if (savedUrl.isNotBlank()) {
            serverUrlInput.setText(savedUrl)
        }

        view.findViewById<Button>(R.id.changeServer).setOnClickListener {
            serverUrlInput.visibility = View.VISIBLE
            serverUrlInput.requestFocus()
        }

        loginBtn.setOnClickListener {
            val serverUrl = serverUrlInput.text.toString().trim()
            if (serverUrl.isEmpty()) {
                errorText.text = "Please enter the Server URL."
                errorText.visibility = View.VISIBLE
                return@setOnClickListener
            }
            AdminApiClient.setServerUrl(requireContext(), serverUrl)

            val username = usernameInput.text.toString().trim()
            val password = passwordInput.text.toString().trim()

            if (username.isEmpty()) {
                errorText.text = "Admin username is required."
                errorText.visibility = View.VISIBLE
                return@setOnClickListener
            }
            if (password.isEmpty()) {
                errorText.text = "Password is required."
                errorText.visibility = View.VISIBLE
                return@setOnClickListener
            }

            errorText.visibility = View.GONE
            progressBar.visibility = View.VISIBLE
            loginBtn.isEnabled = false

            AdminApiClient.adminLogin(username, password) { success, error, user ->
                progressBar.visibility = View.GONE
                loginBtn.isEnabled = true

                if (success && user != null) {
                    AdminApiClient.setToken(requireContext(), user.token)
                    Toast.makeText(requireContext(), "Welcome ${user.username}", Toast.LENGTH_SHORT).show()
                    (activity as? AdminMainActivity)?.showDashboard()
                } else {
                    errorText.text = error ?: "Incorrect admin credentials. Please try again."
                    errorText.visibility = View.VISIBLE
                }
            }
        }

        return view
    }
}
