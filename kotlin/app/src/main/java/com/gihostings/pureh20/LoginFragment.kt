package com.gihostings.pureh20

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Toast
import androidx.fragment.app.Fragment
import com.gihostings.pureh20.databinding.FragmentLoginBinding
import java.util.concurrent.Executors

class LoginFragment : Fragment() {
    private var _binding: FragmentLoginBinding? = null
    private val binding get() = _binding!!
    private val executor = Executors.newSingleThreadExecutor()

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = FragmentLoginBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)

        binding.btnLogin.setOnClickListener {
            val username = binding.etUsername.text.toString().trim()
            val password = binding.etPassword.text.toString()

            if (username.isBlank() || password.isBlank()) {
                Toast.makeText(context, "Enter username and password.", Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }

            performLogin(username, password)
        }

        binding.btnSignup.setOnClickListener {
            (activity as? MainActivity)?.showSignup()
        }
    }

    private fun performLogin(username: String, password: String) {
        binding.progressBar.visibility = View.VISIBLE
        binding.btnLogin.isEnabled = false
        binding.tvStatus.text = "Signing in..."

        executor.execute {
            try {
                val response = ApiClient.login(username, password)
                val token = response.getString("token")
                val userJson = response.getJSONObject("user")
                val user = User.fromJson(userJson)

                activity?.runOnUiThread {
                    binding.progressBar.visibility = View.GONE
                    binding.btnLogin.isEnabled = true
                    
                    context?.let { ctx ->
                        ApiClient.saveSession(ctx, token, user.username, user.role)
                        DeviceRegistrar.registerCurrentDevice(ctx) { message ->
                            activity?.runOnUiThread {
                                Toast.makeText(ctx, message, Toast.LENGTH_SHORT).show()
                            }
                        }
                    }
                    (activity as? MainActivity)?.showDashboard()
                }
            } catch (error: Exception) {
                activity?.runOnUiThread {
                    binding.progressBar.visibility = View.GONE
                    binding.btnLogin.isEnabled = true
                    binding.tvStatus.text = "Login failed: ${error.message}"
                }
            }
        }
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
